"""
robust.py - how fragile are the champions, and how converged is the number?

  1. sensitivity: every design parameter moved by -2 % and +2 % (one at a time), plus 16 random joint
     perturbations of 1 % (1 sigma) on all parameters  -> spread of rho*R            (near-scoring zoning)
  2. convergence: the unperturbed champion at 200 / 400 (scoring) / 800 DT cells and 0.15 / 0.075 um ablator cells

  3. numerical stability: 24 copies with the DT radius jittered by 0.05 um (1 sigma), short runs at scoring zoning;
     counts runs in which MULTI returns non-finite numbers (this happens when the laser meets bare solid gold)

  cd cockpit && ../.venv/bin/python robust.py            -> runs/robustness.json
"""
import copy, json, sys
from multiprocessing import Pool
import numpy as np
import agent, engine, optimize
from nanmap import run as short_run

RUNS = engine.ROOT / "runs"
PARAMS = ["r_dt_um", "pulse_params.p_foot", "pulse_params.t0", "pulse_params.tc", "pulse_params.q", "pulse_params.p_main"]


def variants(base):
    out = []
    paths = PARAMS + [f"layers.{i}.thick_um" for i in range(len(base["layers"]))]
    for p in paths:
        v = agent.get_path(base, p)
        for f in (0.98, 1.02):
            nv = v * f
            if p.endswith("p_main"):
                nv = min(nv, engine.P_MAX_TW * 0.999)
            out.append(({"kind": "one", "param": p, "factor": f}, agent.edit(base, {p: nv})))
    rng = np.random.default_rng(1)
    for k in range(16):
        ch = {}
        for p in paths:
            nv = agent.get_path(base, p) * float(1 + 0.01 * rng.normal())
            if p.endswith("p_main"):
                nv = min(nv, engine.P_MAX_TW * 0.999)
            ch[p] = nv
        out.append(({"kind": "joint", "k": k}, agent.edit(base, ch)))
    return out


if __name__ == "__main__":
    ch = json.loads((RUNS / "champions.json").read_text())
    keys = [k for k in sys.argv[1:] if k in ch] or [k for k in ("351", "527", "1053") if k in ch]
    jobs, labs = [], []
    for wl in keys:
        base = ch[wl]["design"]
        b = copy.deepcopy(base)
        jobs.append((b, "n200_d0.15", 24.0, {"tag": "robustness", "wl": int(wl), "source": "robust", "control": True}))
        labs.append((wl, {"kind": "control"}))
        for lab, d in variants(base):
            if engine.check_design(d):
                continue
            jobs.append((d, "n200_d0.15", 24.0, {"tag": "robustness", "wl": int(wl), "source": "robust", **lab}))
            labs.append((wl, lab))
        for z in ("n800_d0.15", "n400_d0.075", "n800_d0.075"):
            jobs.append((copy.deepcopy(base), z, 24.0, {"tag": "convergence", "wl": int(wl), "source": "robust"}))
            labs.append((wl, {"kind": "zoning", "zoning": z}))
    rng = np.random.default_rng(7)
    sjobs = [(agent.edit(ch[wl]["design"], {"r_dt_um": ch[wl]["design"]["r_dt_um"] + float(rng.normal(0, 0.05))}), wl)
             for wl in keys for _ in range(24)]
    with Pool(8) as pool:
        recs = pool.map(optimize._eval, jobs)
        stab = pool.map(short_run, sjobs)
    out = {}
    for (wl, lab), rec in zip(labs, recs):
        optimize.log(rec)
        r = rec["result"]
        out.setdefault(wl, []).append({**lab, "rhoR": r.get("rhoR", 0.0) if r.get("ok") else None,
                                       "laser_mj": r.get("laser_mj"), "alpha": r.get("alpha_at_peak")})
    summary = {}
    for wl, rows in out.items():
        ctrl = next(r["rhoR"] for r in rows if r["kind"] == "control")
        one = [r for r in rows if r["kind"] == "one" and r["rhoR"]]
        joint = [r["rhoR"] for r in rows if r["kind"] == "joint" and r["rhoR"]]
        worst = min(one, key=lambda r: r["rhoR"])
        sens = {}
        for r in one:
            sens[r["param"]] = max(sens.get(r["param"], 0.0), abs(r["rhoR"] / ctrl - 1) * 100)
        summary[wl] = {
            "score_zoning_rhoR": ch[wl]["result"]["rhoR"], "control_n200": ctrl,
            "one_at_a_time_2pct": {"worst_rhoR": worst["rhoR"], "worst_param": worst["param"], "worst_factor": worst["factor"],
                                   "worst_loss_pct": (1 - worst["rhoR"] / ctrl) * 100,
                                   "sensitivity_pct_per_2pct": dict(sorted(sens.items(), key=lambda kv: -kv[1]))},
            "joint_1pct_sigma": {"n": len(joint), "mean": float(np.mean(joint)), "min": float(np.min(joint)),
                                 "std": float(np.std(joint)), "failed": sum(1 for r in rows if r["kind"] == "joint" and not r["rhoR"])},
            "stability_finite_runs": [sum(1 for w, ok in stab if w == wl and ok), sum(1 for w, ok in stab if w == wl)],
            "convergence": {**{r["zoning"]: r["rhoR"] for r in rows if r["kind"] == "zoning"},
                            "n200_d0.15": ctrl, "n400_d0.15 (scoring)": ch[wl]["result"]["rhoR"]},
        }
        s = summary[wl]
        print(f"{wl} nm: score {s['score_zoning_rhoR']:.4f} | n200 {ctrl:.4f} | worst single 2% change: {worst['param']} x{worst['factor']} -> "
              f"{worst['rhoR']:.4f} ({-s['one_at_a_time_2pct']['worst_loss_pct']:+.1f} %) | joint 1% sigma: mean {s['joint_1pct_sigma']['mean']:.4f} "
              f"min {s['joint_1pct_sigma']['min']:.4f} | finite {s['stability_finite_runs']} | convergence {s['convergence']}", flush=True)
    old = json.loads((RUNS / "robustness.json").read_text()) if (RUNS / "robustness.json").exists() else {}
    old.update(summary)
    (RUNS / "robustness.json").write_text(json.dumps(old, indent=1))
