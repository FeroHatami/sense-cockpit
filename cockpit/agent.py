"""
agent.py - the "AI agents & ML" box of the cockpit.

    physicist (plain language)  ->  PLANNER  ->  experiment plan (JSON)
                                    GUARD    ->  every design is rule-checked
                                    RUNNER   ->  MULTI-IFE runs in parallel
                                    ANALYST  ->  verdict + suggested next step

Planner / analyst use an LLM when one is reachable:
    1. ANTHROPIC_API_KEY  -> Anthropic Messages API
    2. `claude -p`        -> Claude Code CLI (if logged in)
    3. otherwise          -> built-in deterministic physics planner (offline)

The LLM never touches MULTI-IFE directly: it can only emit a plan in a small
JSON schema; the guard validates every design against the hackathon parameter
list before anything is run.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import subprocess
import time
import urllib.request
from multiprocessing import Pool

import numpy as np

import engine
import optimize

MODEL = os.environ.get("COCKPIT_MODEL", "claude-sonnet-5-5")
CHAMPIONS = engine.ROOT / "runs" / "champions.json"

PARAM_DOC = """Editable parameters of a design (paths):
  r_dt_um                    radius of the solid cryogenic DT sphere [um]
  layers.<i>.thick_um        thickness of layer i (0 = innermost = pusher next to the DT; last = outer ablator) [um]
  layers.<i>.material        'Be', 'Al' or 'Au' (CH and HDC are forbidden; Be cannot be mixed with Al/Au)
  pulse_params.p_foot        foot power [TW]
  pulse_params.t0            time at which the isentropic (Kidder) rise starts [ns]
  pulse_params.tc            virtual collapse time of the Kidder law [ns]
  pulse_params.q             exponent of the Kidder law P = P_foot (1-s^2)^-q
  pulse_params.p_main        flat-top power [TW] (<= 327)
  pulse_params.p_picket      optional picket power at t=0.1 ns [TW]
  pulse_params.e_frac        fraction of the energy budget that is used (<= 1)
  pulse_params.t_end         (free-form 'knots' pulses) end of the pulse [ns]
  pulse_params.logp.<i>      (free-form 'knots' pulses) log10 of knot power i [TW]
Fixed by the organisers (cannot be changed, enforced by the guard): wavelengths 351/527/1053 nm with
1.0/1.5/2.0 MJ, P <= 330 TW, pulse inside 0-15 ns, spherical 1D, flf 0.06, 3D ray tracing, solid DT sphere."""

PLAN_SCHEMA = """Return ONLY a JSON object:
{
 "hypothesis": "<the physicist's idea restated as a testable statement>",
 "rationale": "<2-3 sentences of physics reasoning>",
 "experiments": [
   {"kind": "scan", "title": "...", "wavelength_nm": 351,
    "vary": {"<path>": [v1, v2, ...]}},            // 1 or 2 paths, <= 24 runs in total
   {"kind": "optimize", "title": "...", "wavelength_nm": 351,
    "free": ["<path>", ...], "evals": 96, "span": 1.5}   // local CMA-ES around the champion, factor 'span'
 ],
 "expected": "<what result would support / refute the hypothesis>"
}
Scans and optimisations always start from the current champion design of that wavelength."""


# ----------------------------------------------------------------------------
# LLM back-ends
# ----------------------------------------------------------------------------
def llm_backend() -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic-api"
    if os.environ.get("COCKPIT_USE_CLAUDE_CLI") == "1":
        return "claude-cli"
    return "offline"


def llm(system: str, prompt: str, timeout: int = 120) -> str | None:
    be = llm_backend()
    try:
        if be == "anthropic-api":
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=json.dumps({"model": MODEL, "max_tokens": 2000, "system": system,
                                 "messages": [{"role": "user", "content": prompt}]}).encode(),
                headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                         "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.loads(r.read())
            return "".join(b.get("text", "") for b in out.get("content", []))
        if be == "claude-cli":
            p = subprocess.run(["claude", "-p", "--output-format", "text", "--system-prompt", system],
                               input=prompt, capture_output=True, text=True, timeout=timeout)
            if p.returncode == 0 and p.stdout.strip() and "Failed to authenticate" not in p.stdout:
                return p.stdout
    except Exception:
        return None
    return None


def _extract_json(txt: str):
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


# ----------------------------------------------------------------------------
# champion handling / design editing
# ----------------------------------------------------------------------------
def champion(wl: int) -> dict | None:
    if CHAMPIONS.exists():
        c = json.loads(CHAMPIONS.read_text())
        if str(wl) in c:
            return c[str(wl)]["design"]
    return None


def get_path(d: dict, path: str):
    cur = d
    for k in path.split("."):
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    return cur


def set_path(d: dict, path: str, val):
    keys = path.split(".")
    cur = d
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    k = keys[-1]
    if isinstance(cur, list):
        cur[int(k)] = val
    else:
        cur[k] = val


def edit(base: dict, changes: dict) -> dict:
    d = copy.deepcopy(base)
    d.pop("pulse", None)
    d.pop("_x", None)
    for p, v in changes.items():
        set_path(d, p, v)
    return optimize.finalize(d)


def summarise(design: dict) -> str:
    lay = " + ".join(f"{l['material']} {l['thick_um']:.1f} um" for l in design.get("layers", [])) or "bare"
    pp = design.get("pulse_params", {})
    keys = [k for k in ("p_foot", "t0", "tc", "q", "p_main", "p_picket", "e_frac", "t_end") if k in pp]
    return (f"R_DT {design['r_dt_um']:.1f} um, ablator {lay}; pulse "
            + ", ".join(f"{k}={pp[k]:.3g}" for k in keys))


# ----------------------------------------------------------------------------
# offline planner (no LLM available)
# ----------------------------------------------------------------------------
SYN = [
    (r"ablator|beryllium|\bbe\b|shell|pusher|coating|aluminium|aluminum|layer", "layers.0.thick_um", "um"),
    (r"radius|sphere size|target size|bigger target|smaller target|larger target|fuel mass|dt size", "r_dt_um", "um"),
    (r"picket|pre-?pulse", "pulse_params.p_picket", "TW"),
    (r"foot", "pulse_params.p_foot", "TW"),
    (r"peak power|main power|flat.?top|maximum power|plateau", "pulse_params.p_main", "TW"),
    (r"collapse|\btc\b|ramp end|rise time|later rise|earlier rise|timing|shock timing", "pulse_params.tc", "ns"),
    (r"exponent|steep|\bq\b|kidder", "pulse_params.q", ""),
    (r"energy budget|less energy|more energy|energy fraction|laser energy|full energy|budget", "pulse_params.e_frac", ""),
    (r"\bt0\b|ramp start|foot length|longer foot|shorter foot|foot duration", "pulse_params.t0", "ns"),
]


def offline_plan(text: str, wl: int, base: dict) -> dict:
    low = text.lower()
    for w, pat in ((351, r"351|3\s*(ω|w|omega)|\buv\b"), (527, r"527|2\s*(ω|w|omega)|green"),
                   (1053, r"1053|1\s*(ω|w|omega)|infra")):
        if re.search(pat, low):
            wl = w
            break
    paths = []
    nlay = len(base.get("layers", []))
    syn = list(SYN)
    if nlay >= 2:   # outer layer = ablator, inner layer = pusher
        syn[0] = (r"ablator|aluminium|aluminum|\bal\b|beryllium|\bbe\b|coating|outer layer", f"layers.{nlay - 1}.thick_um", "um")
        syn.insert(0, (r"pusher|gold|\bau\b|tamper|inner layer|high-z|heavy", "layers.0.thick_um", "um"))
    for pat, path, _ in syn:
        if re.search(pat, low) and path not in paths:
            try:
                get_path(base, path)
            except Exception:
                continue
            paths.append(path)
    if "foot length" in low or "longer foot" in low or "foot duration" in low:
        paths = [p for p in paths if p != "pulse_params.p_foot"] or paths
    # numbers: an explicit range wins; otherwise a list.  Context numbers such as
    # "15 ns window", "330 TW limit" or the wavelength are ignored.
    clean = re.sub(r"\b15\s*ns\b|\b330\s*tw\b|\b(351|527|1053)\s*(nm)?\b|\b\d(\.\d)?\s*mj\b|\b[123]\s*(ω|w|omega)\b", " ", low)
    rng_m = re.search(r"(?:from|between)\s+(\d+(?:\.\d+)?)\s*(?:um|µm|tw|ns)?\s*(?:to|and|-|–)\s*(\d+(?:\.\d+)?)", clean)
    nums = ([float(rng_m.group(1)), float(rng_m.group(2))] if rng_m
            else [float(x) for x in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)", clean)])
    want_opt = bool(re.search(r"optimi[sz]e|tune|find the best|best value|maximi[sz]e|search", low))
    if not paths:
        paths = ["r_dt_um", "layers.0.thick_um"] if want_opt else ["layers.0.thick_um"]
    exps = []
    if want_opt:
        exps.append({"kind": "optimize", "title": "Local optimisation of " + ", ".join(p.split(".")[-1] for p in paths),
                     "wavelength_nm": wl, "free": paths[:6], "evals": 96, "span": 1.5})
    else:
        vary = {}
        for i, p in enumerate(paths[:2]):
            b = float(get_path(base, p))
            if i == 0 and len(nums) == 2:
                vals = np.linspace(nums[0], nums[1], 7).tolist()
            elif i == 0 and len(nums) >= 3:
                vals = nums[:10]
            else:
                f = [0.5, 0.7, 0.85, 1.0, 1.2, 1.5, 2.0] if len(paths) == 1 else [0.6, 0.8, 1.0, 1.3, 1.7]
                vals = [b * x for x in f]
            if p.endswith("e_frac"):
                vals = [min(1.0, v) for v in vals]
            if p.endswith("p_main") or p.endswith("p_picket"):
                vals = [min(optimize.P_CAP, v) for v in vals]
            vary[p] = sorted(set(round(v, 4) for v in vals))
        exps.append({"kind": "scan", "title": "Scan of " + " x ".join(p.split(".")[-1] for p in vary),
                     "wavelength_nm": wl, "vary": vary})
    return {"hypothesis": text.strip(), "rationale": "Offline planner: mapped the statement onto design "
            "parameters and built a controlled comparison around the current champion "
            "(all other parameters held fixed).",
            "experiments": exps,
            "expected": "A clear maximum or monotonic trend of rho*R versus the varied parameter.",
            "_planner": "offline"}


# ----------------------------------------------------------------------------
# plan -> runs
# ----------------------------------------------------------------------------
def make_plan(text: str, wl: int) -> dict:
    base = champion(wl)
    sysmsg = ("You are the planning agent of an inertial-fusion design cockpit. A physicist states an idea; you turn it "
              "into a small, controlled set of MULTI-IFE 1D radiation-hydrodynamics runs. The only figure of merit is the "
              "volume-averaged areal density rho*R = 3M/(4 pi R^2) of the DT (g/cm2); do not reason about yield or gain.\n" + PARAM_DOC + "\n" + PLAN_SCHEMA)
    prompt = (f"Selected wavelength: {wl} nm.\nCurrent champion design: {summarise(base) if base else 'none'}\n"
              f"Champion parameters JSON: {json.dumps({k: base[k] for k in ('r_dt_um', 'layers', 'pulse_params')}) if base else '{}'}\n\n"
              f"Physicist: {text}")
    out = llm(sysmsg, prompt)
    plan = _extract_json(out) if out else None
    if plan and isinstance(plan.get("experiments"), list) and plan["experiments"]:
        plan["_planner"] = llm_backend()
        return plan
    return offline_plan(text, wl, base)


def expand(plan: dict, emit) -> list[tuple[dict, dict]]:
    """Turn the scan experiments of a plan into rule-checked (design, label) pairs."""
    out = []
    for ei, ex in enumerate(plan["experiments"]):
        if ex.get("kind") != "scan":
            continue
        wl = int(ex.get("wavelength_nm", 351))
        base = champion(wl)
        if base is None:
            emit({"type": "error", "text": f"no champion design for {wl} nm yet"})
            continue
        vary = ex.get("vary", {})
        paths = list(vary)[:2]
        grids = [vary[p] for p in paths]
        combos = [[a] for a in grids[0]] if len(paths) == 1 else [[a, b] for a in grids[0] for b in grids[1]]
        for c in combos[:24]:
            ch = dict(zip(paths, c))
            try:
                d = edit(base, ch)
                viol = engine.check_design(d)
            except Exception as e:  # noqa
                viol = [str(e)]
            if viol:
                emit({"type": "guard", "text": f"rejected {ch}: {'; '.join(viol)}"})
                continue
            out.append((d, {"exp": ei, "changes": ch}))
        # always include the unmodified champion as the control
        out.append((copy.deepcopy(base), {"exp": ei, "changes": {}, "control": True}))
    return out


def local_optimize(ex: dict, zoning: str, texit: float, emit, tag: str, workers: int = 6):
    wl = int(ex.get("wavelength_nm", 351))
    base = champion(wl)
    free = [p for p in ex.get("free", []) if not p.endswith("material")][:8]
    span = float(ex.get("span", 1.5))
    evals = int(min(ex.get("evals", 96), 400))
    b0 = []
    for p in list(free):
        try:
            b0.append(float(get_path(base, p)))
        except Exception:
            free.remove(p)
    if not free:
        emit({"type": "error", "text": "nothing to optimise"})
        return []
    rng = np.random.default_rng(int(time.time()))
    lam = 12
    es = optimize.CMA(np.full(len(free), 0.5), 0.2, lam, rng)

    def to_design(x):
        ch = {}
        for xi, p, b in zip(x, free, b0):
            if p.endswith("e_frac"):
                ch[p] = float(np.clip(b + (xi - 0.5) * 0.4, 0.3, 1.0))
            elif ".logp." in p:
                ch[p] = float(np.clip(b + (xi - 0.5) * 1.0, -1.5, math.log10(optimize.P_CAP)))
            else:
                ch[p] = float(b * span ** (2 * xi - 1))
        return edit(base, ch), ch

    recs_all = []
    done = 0
    with Pool(workers) as pool:
        while done < evals:
            xs = es.ask()
            pairs = [to_design(x) for x in xs]
            jobs, idx = [], []
            fs = [0.0] * len(xs)
            for i, (d, ch) in enumerate(pairs):
                if engine.check_design(d):
                    continue
                jobs.append((d, zoning, texit, {"tag": tag, "wl": wl, "source": "agent-opt", "changes": ch}))
                idx.append(i)
            recs = pool.map(optimize._eval, jobs)
            for i, r in zip(idx, recs):
                optimize.log(r)
                fs[i] = r["result"].get("rhoR", 0.0) if r["result"].get("ok") else 0.0
                recs_all.append(r)
            es.tell(xs, fs)
            done += len(xs)
            emit({"type": "progress", "text": f"generation {es.gen}: best so far "
                  f"{max(r['result'].get('rhoR', 0) for r in recs_all):.4f} g/cm2 ({done}/{evals} runs)"})
    return recs_all


def analyse(plan: dict, rows: list[dict], control: float | None) -> dict:
    """rows: [{changes, rhoR, ...}]"""
    best = max(rows, key=lambda r: r["rhoR"]) if rows else None
    facts = {"n_runs": len(rows), "control_rhoR": control,
             "best_rhoR": best["rhoR"] if best else None, "best_changes": best["changes"] if best else None}
    table = "\n".join(f"{json.dumps(r['changes'])} -> rhoR {r['rhoR']:.4f} g/cm2, t_peak {r.get('t_peak_ns', 0):.2f} ns, "
                      f"alpha {r.get('alpha', 0):.2f}, absorbed {r.get('absorbed_mj', 0):.3f} MJ" for r in rows[:40])
    sysmsg = ("You are the analysis agent of an inertial-fusion design cockpit. Given a hypothesis and MULTI-IFE results, "
              "write a verdict for the physicist: 3-5 sentences, state SUPPORTED / REFUTED / INCONCLUSIVE first, give the "
              "physical reason, and propose one concrete next experiment. Plain text, no markdown.")
    prompt = (f"Hypothesis: {plan.get('hypothesis')}\nExpected: {plan.get('expected')}\n"
              f"Control (champion) rhoR: {control}\nResults:\n{table}")
    txt = llm(sysmsg, prompt)
    if not txt:
        txt = offline_verdict(rows, control)
    facts["verdict"] = txt.strip()
    return facts


def offline_verdict(rows, control) -> str:
    if not rows:
        return "INCONCLUSIVE - no valid runs."
    best = max(rows, key=lambda r: r["rhoR"])
    msg = []
    gain = (best["rhoR"] / control - 1) * 100 if control else None
    one = [r for r in rows if len(r["changes"]) == 1]
    trend = ""
    if len(one) >= 3:
        k = next(iter(one[0]["changes"]))
        pts = sorted((r["changes"][k], r["rhoR"]) for r in one)
        ys = [p[1] for p in pts]
        imax = int(np.argmax(ys))
        name = k.split(".")[-1]
        if imax == 0:
            trend = f"rho*R falls monotonically as {name} increases; the optimum lies at or below {pts[0][0]:.4g}."
        elif imax == len(ys) - 1:
            trend = f"rho*R rises monotonically with {name}; the optimum lies at or above {pts[-1][0]:.4g}."
        else:
            trend = f"rho*R has an interior maximum near {name} = {pts[imax][0]:.4g}."
    if gain is not None and gain > 0.5:
        msg.append(f"SUPPORTED - the best variant reaches {best['rhoR']:.4f} g/cm2, {gain:+.1f} % versus the champion "
                   f"({control:.4f}).")
    elif gain is not None:
        msg.append(f"REFUTED - no variant beats the champion ({control:.4f} g/cm2); best variant {best['rhoR']:.4f} "
                   f"({gain:+.1f} %).")
    else:
        msg.append(f"Best variant: {best['rhoR']:.4f} g/cm2.")
    if trend:
        msg.append(trend)
    msg.append(f"Best changes: {json.dumps(best['changes'])}. Adiabat at peak {best.get('alpha', 0):.2f}, "
               f"absorbed {best.get('absorbed_mj', 0):.3f} MJ, peak at {best.get('t_peak_ns', 0):.2f} ns.")
    msg.append("Next: re-run the best variant with the scoring zoning (400 DT cells) before promoting it to champion.")
    return " ".join(msg)


def run_job(text: str, wl: int, zoning: str, emit, tag: str, workers: int = 6, texit: float = 22.0):
    """Full loop for one hypothesis.  `emit(event_dict)` streams progress to the UI."""
    emit({"type": "status", "text": f"planning ({llm_backend()} planner)"})
    plan = make_plan(text, wl)
    emit({"type": "plan", "plan": plan})
    rows = []
    control = None
    pairs = expand(plan, emit)
    if pairs:
        emit({"type": "status", "text": f"guard passed {len(pairs)} designs - running MULTI-IFE ({zoning} zoning)"})
        jobs = [(d, zoning, texit, {"tag": tag, "wl": d["wavelength_nm"], "source": "agent-scan",
                                    "hypothesis": text, **lab}) for d, lab in pairs]
        with Pool(workers) as pool:
            for rec in pool.imap(optimize._eval, jobs):
                optimize.log(rec)
                r = rec["result"]
                row = {"changes": rec["meta"].get("changes", {}), "rhoR": r.get("rhoR", 0.0),
                       "t_peak_ns": r.get("t_peak_ns"), "alpha": r.get("alpha_at_peak"),
                       "absorbed_mj": r.get("absorbed_mj"), "laser_mj": r.get("laser_mj"),
                       "rho_mean": r.get("rho_mean_peak"), "control": rec["meta"].get("control", False)}
                if row["control"]:
                    control = row["rhoR"]
                else:
                    rows.append(row)
                emit({"type": "run", "row": row})
    for ex in plan["experiments"]:
        if ex.get("kind") == "optimize":
            emit({"type": "status", "text": f"local CMA-ES: {ex.get('title', '')}"})
            base = champion(int(ex.get("wavelength_nm", wl)))
            if control is None and base is not None:
                c = optimize._eval((base, zoning, texit, {"tag": tag, "wl": wl, "source": "agent-control"}))
                optimize.log(c)
                control = c["result"].get("rhoR", 0.0)
                emit({"type": "run", "row": {"changes": {}, "rhoR": control, "control": True,
                                             "t_peak_ns": c["result"].get("t_peak_ns"),
                                             "alpha": c["result"].get("alpha_at_peak")}})
            recs = local_optimize(ex, zoning, texit, emit, tag, workers)
            recs.sort(key=lambda r: -r["result"].get("rhoR", 0))
            for rec in recs[:8]:
                r = rec["result"]
                row = {"changes": {k: round(v, 5) for k, v in rec["meta"].get("changes", {}).items()},
                       "rhoR": r.get("rhoR", 0.0), "t_peak_ns": r.get("t_peak_ns"), "alpha": r.get("alpha_at_peak"),
                       "absorbed_mj": r.get("absorbed_mj"), "laser_mj": r.get("laser_mj"),
                       "rho_mean": r.get("rho_mean_peak")}
                rows.append(row)
                emit({"type": "run", "row": row})
    emit({"type": "status", "text": "analysing"})
    res = analyse(plan, rows, control)
    emit({"type": "analysis", "analysis": res})
    return {"plan": plan, "rows": rows, "analysis": res}
