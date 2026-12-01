"""
server.py - Fusion Cockpit backend (stdlib only).

    python cockpit/server.py [--port 8765]

Serves the single-page UI (web/index.html) and a small JSON API on top of
  * runs/db.jsonl        every MULTI-IFE run ever made (append-only)
  * runs/champions.json  verified best design per wavelength
  * runs/logbook.jsonl   hypotheses, plans and verdicts (the research trail)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent  # noqa: E402
import engine  # noqa: E402
import optimize  # noqa: E402

RUNS = engine.ROOT / "runs"
DB = RUNS / "db.jsonl"
LOGBOOK = RUNS / "logbook.jsonl"
DETAIL = RUNS / "detail"
SUBMISSION = engine.ROOT / "submission"


# ----------------------------------------------------------------------------
# incremental index of db.jsonl
# ----------------------------------------------------------------------------
class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.offset = 0
        self.rows = []       # compact summaries
        self.offsets = []    # byte offset of each record

    def refresh(self):
        with self.lock:
            if not DB.exists():
                return
            size = DB.stat().st_size
            if size <= self.offset:
                return
            with open(DB, "rb") as f:
                f.seek(self.offset)
                while True:
                    pos = f.tell()
                    line = f.readline()
                    if not line or not line.endswith(b"\n"):
                        break
                    try:
                        rec = json.loads(line)
                    except Exception:
                        self.offset = f.tell()
                        continue
                    self.rows.append(self._summ(rec, len(self.rows)))
                    self.offsets.append(pos)
                    self.offset = f.tell()

    @staticmethod
    def _summ(rec, i):
        d, r, m = rec["design"], rec["result"], rec.get("meta", {})
        pp = d.get("pulse_params", {})
        lay = d.get("layers", [])
        p = d.get("pulse", {})
        return {
            "id": i, "ts": rec.get("ts", 0), "wl": int(d.get("wavelength_nm", 0)),
            "tag": m.get("tag", ""), "src": m.get("source", ""), "fam": m.get("family", d.get("_family", "")),
            "zoning": r.get("zoning", ""), "ok": bool(r.get("ok")),
            "r_dt": d.get("r_dt_um"), "layers": "+".join(f"{l['material']}{l['thick_um']:.0f}" for l in lay) or "bare",
            "mat": "+".join(l["material"] for l in lay) or "bare",
            "th": sum(l["thick_um"] for l in lay),
            "rhoR": round(r.get("rhoR", 0.0), 5), "t_peak": r.get("t_peak_ns"), "rho": r.get("rho_mean_peak"),
            "alpha": r.get("alpha_at_peak"), "abs": r.get("absorbed_mj"), "laser": r.get("laser_mj"),
            "mf": r.get("mass_frac_peak"), "conv": r.get("r_conv"), "v": r.get("vimplo_max_km_s"),
            "p_peak": max(p.get("p_tw", [0])) if p else None, "t_end": (p.get("t_ns") or [0])[-1] if p else None,
            "p_foot": pp.get("p_foot"), "tc": pp.get("tc"), "q": pp.get("q"), "t0": pp.get("t0"),
            "texit": r.get("t_end_ns"),
        }

    def record(self, i: int) -> dict:
        with open(DB, "rb") as f:
            f.seek(self.offsets[i])
            return json.loads(f.readline())


IDX = Index()
JOBS: dict[str, dict] = {}
JOB_LOCK = threading.Lock()


def champions() -> dict:
    p = RUNS / "champions.json"
    return json.loads(p.read_text()) if p.exists() else {}


def state() -> dict:
    IDX.refresh()
    rows = IDX.rows
    out = {"n_runs": len(rows), "wavelengths": {}, "campaigns": [], "llm": agent.llm_backend(),
           "rules": {"energy_mj": engine.ENERGY_MJ, "p_max_tw": engine.P_MAX_TW, "window_ns": engine.T_WINDOW_NS}}
    ch = champions()
    camp = {}
    hist = {}
    for r in rows:
        if not r["ok"]:
            continue
        c = camp.setdefault(r["tag"], {"tag": r["tag"], "wl": r["wl"], "n": 0, "best": 0.0, "t0": r["ts"], "t1": r["ts"],
                                       "src": r["src"], "mat": r["mat"], "fam": r["fam"], "zoning": r["zoning"]})
        c["n"] += 1
        c["t1"] = r["ts"]
        if r["rhoR"] > c["best"]:
            c["best"] = r["rhoR"]
            c["best_id"] = r["id"]
        if not (r["zoning"] == "score" or r["zoning"].endswith("_d0.15")):
            cn = hist.setdefault(r["wl"], {"n": 0, "best": 0.0, "curve": [], "coarse": 0})
            cn["coarse"] = cn.get("coarse", 0) + 1
            continue
        h = hist.setdefault(r["wl"], {"n": 0, "best": 0.0, "curve": [], "coarse": 0})
        h["n"] += 1
        if r["rhoR"] > h["best"]:
            h["best"] = r["rhoR"]
            h["curve"].append([h["n"], r["rhoR"], r["id"]])
    for wl in (351, 527, 1053):
        h = hist.get(wl, {"n": 0, "best": 0.0, "curve": [], "coarse": 0})
        w = {"n": h["n"], "n_coarse": h.get("coarse", 0), "best_any": h["best"], "curve": h["curve"][-400:], "energy_mj": engine.ENERGY_MJ[wl]}
        c = ch.get(str(wl))
        if c:
            w["champion"] = {"result": {k: v for k, v in c["result"].items() if k not in ("series", "profiles")},
                             "summary": agent.summarise(c["design"]), "design": c["design"],
                             "checks": c.get("checks", {})}
        out["wavelengths"][wl] = w
    out["campaigns"] = sorted(camp.values(), key=lambda c: -c["t1"])[:60]
    out["jobs"] = [{"id": j["id"], "text": j["text"], "status": j["status"], "wl": j["wl"], "t": j["t"]}
                   for j in sorted(JOBS.values(), key=lambda j: -j["t"])][:20]
    return out


def runs(q: dict) -> dict:
    IDX.refresh()
    wl = int(q.get("wl", ["0"])[0])
    tag = q.get("tag", [""])[0]
    limit = int(q.get("limit", ["3000"])[0])
    rows = [r for r in IDX.rows if r["ok"] and (not wl or r["wl"] == wl) and (not tag or r["tag"] == tag)]
    fine = [r for r in rows if r["zoning"] == "score" or r["zoning"].endswith("_d0.15")]
    top = sorted(fine or rows, key=lambda r: -r["rhoR"])[:200]
    if len(fine) > limit:
        step = len(fine) / limit
        fine = [fine[int(i * step)] for i in range(limit)]
    if len(rows) > limit:
        step = len(rows) / limit
        rows = [rows[int(i * step)] for i in range(limit)]
    seen = {r["id"] for r in rows}
    rows = rows + [r for r in fine + top if r["id"] not in seen and not seen.add(r["id"])]
    return {"rows": rows, "top": top[:40]}


def detail(i: int, zoning: str = "n200_d0.15") -> dict:
    IDX.refresh()
    rec = IDX.record(i)
    d = rec["design"]
    return design_detail(d, zoning, base=rec)


def design_detail(d: dict, zoning: str = "n200_d0.15", base: dict | None = None, texit: float = 30.0) -> dict:
    DETAIL.mkdir(exist_ok=True)
    key = engine.design_hash({k: v for k, v in d.items() if not k.startswith("_")}, zoning + f"_{texit}")
    f = DETAIL / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text())
    r = engine.run_design(d, zoning=zoning, texit_ns=texit, want_profiles=True, ns_bout=4, dt_bout_ns=0.2)
    r.pop("series", None)
    t, p = engine.resolve_pulse(d)
    r0 = (d["r_dt_um"] + sum(l["thick_um"] for l in d.get("layers", []))) * 1e-4
    import math
    out = {"design": d, "result": r, "pulse": {"t_ns": t, "p_tw": p},
           "violations": engine.check_design(d), "summary": agent.summarise(d),
           "intensity_peak_w_cm2": max(p) * 1e12 / (4 * math.pi * r0 ** 2),
           "meta": (base or {}).get("meta", {})}
    f.write_text(json.dumps(out))
    return out


def start_job(text: str, wl: int, zoning: str) -> str:
    jid = uuid.uuid4().hex[:8]
    job = {"id": jid, "text": text, "wl": wl, "zoning": zoning, "status": "running", "events": [], "t": time.time()}
    with JOB_LOCK:
        JOBS[jid] = job

    def emit(ev):
        ev["t"] = time.time()
        job["events"].append(ev)

    def work():
        try:
            res = agent.run_job(text, wl, zoning, emit, tag=f"agent_{jid}")
            job["status"] = "done"
            with open(LOGBOOK, "a") as f:
                f.write(json.dumps({"ts": time.time(), "author": "physicist (cockpit)", "wl": wl, "hypothesis": text,
                                    "planner": res["plan"].get("_planner"), "plan": res["plan"],
                                    "n_runs": len(res["rows"]), "verdict": res["analysis"].get("verdict"),
                                    "best_rhoR": res["analysis"].get("best_rhoR"),
                                    "control_rhoR": res["analysis"].get("control_rhoR"), "tag": f"agent_{jid}"}) + "\n")
        except Exception as e:  # noqa
            job["status"] = "error"
            emit({"type": "error", "text": f"{e}\n{traceback.format_exc()[-800:]}"})

    threading.Thread(target=work, daemon=True).start()
    return jid


LADDER = [
    {"v": 0.17, "title": "Flat full-power pulse", "text": "One strong shock heats the fuel (adiabat 15-60). Hot fuel cannot be squeezed."},
    {"v": 0.50, "title": "Random search", "text": "Best of 2,400 random designs. The landscape is all cliffs: this is a shock-timing problem."},
    {"v": 0.86, "title": "Kidder-type pulse", "text": "A gentle foot, then a power rise timed to end inside the 15 ns window keeps the fuel cold (adiabat ~2)."},
    {"v": 1.158, "title": "Gold pusher", "text": "A thin gold layer under the aluminium ablator splits the drive into weak shocks and doubles the absorbed energy."},
    {"v": None, "title": "Autopilot", "text": "Memory of every run + surrogate model + LLM critic refine the design after the classical optimiser has converged."},
]


def story() -> dict:
    ch = champions()
    out = {"ladder": [dict(s) for s in LADDER], "champions": {}, "efficiency": [], "robustness": {}}
    for wl in ("351", "527", "1053"):
        c = ch.get(wl)
        if not c:
            continue
        r, d = c["result"], c["design"]
        out["champions"][wl] = {"rhoR": r["rhoR"], "laser_mj": r["laser_mj"], "absorbed_mj": r["absorbed_mj"],
                                "budget_mj": engine.ENERGY_MJ[int(wl)], "alpha": r.get("alpha_at_peak"),
                                "rho_mean": r.get("rho_mean_peak"), "t_peak_ns": r.get("t_peak_ns"),
                                "r_dt_um": d["r_dt_um"], "layers": d["layers"]}
    if "351" in out["champions"]:
        out["ladder"][-1]["v"] = out["champions"]["351"]["rhoR"]
    for name, key in (("efficiency_study.json", "efficiency"), ("robustness.json", "robustness")):
        f = RUNS / name
        if f.exists():
            try:
                out[key] = json.loads(f.read_text())
            except Exception:
                pass
    return out


AUTOPILOT = {"proc": None}


def autopilot_state() -> dict:
    f = RUNS / "autopilot_progress.jsonl"
    rows = []
    if f.exists():
        for line in f.read_text().splitlines()[-60:]:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    p = AUTOPILOT["proc"]
    return {"running": bool(p and p.poll() is None), "rounds": rows}


def autopilot_start(wl: int, layers: str, rounds: int) -> dict:
    import subprocess, sys
    p = AUTOPILOT["proc"]
    if p and p.poll() is None:
        return {"error": "autopilot is already running"}
    if layers not in ("Au,Al", "Au,Al,Au,Al", "Be") or wl not in (351, 527, 1053):
        return {"error": "unsupported stack or wavelength"}
    log = open(RUNS / "logs" / f"autopilot_cockpit_{wl}.log", "a")
    AUTOPILOT["proc"] = subprocess.Popen([sys.executable, "autopilot.py", "--wl", str(wl), "--layers", layers,
                                          "--rounds", str(max(1, min(int(rounds), 12))), "--workers", "6"],
                                         cwd=str(HERE), stdout=log, stderr=log)
    return {"started": True}


def logbook() -> list:
    if not LOGBOOK.exists():
        return []
    out = []
    for line in LOGBOOK.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def submission() -> dict:
    out = {"files": {}, "answer": ""}
    if SUBMISSION.exists():
        for f in sorted(SUBMISSION.glob("*.input")):
            out["files"][f.name] = f.read_text()
        a = SUBMISSION / "EFFICIENCY_ANSWER.md"
        if a.exists():
            out["answer"] = a.read_text()
    return out


def _finite(o):
    """NaN/inf from failed MULTI runs are not valid JSON for the browser; send them as null."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _send(self, obj, code=200, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(_finite(obj)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._send((HERE / "web" / "index.html").read_bytes(), ctype="text/html; charset=utf-8")
            if u.path == "/api/state":
                return self._send(state())
            if u.path == "/api/runs":
                return self._send(runs(q))
            if u.path == "/api/detail":
                return self._send(detail(int(q["id"][0]), q.get("zoning", ["n200_d0.15"])[0]))
            if u.path == "/api/champion_detail":
                c = champions().get(q["wl"][0])
                if not c:
                    return self._send({"error": "no champion"}, 404)
                return self._send(design_detail(c["design"], q.get("zoning", ["score"])[0]))
            if u.path == "/api/job":
                j = JOBS.get(q["id"][0])
                return self._send(j or {"error": "unknown job"}, 200 if j else 404)
            if u.path == "/api/story":
                return self._send(story())
            if u.path == "/api/autopilot":
                return self._send(autopilot_state())
            if u.path == "/api/logbook":
                return self._send(logbook())
            if u.path == "/api/submission":
                return self._send(submission())
            if u.path == "/api/deck":
                IDX.refresh()
                rec = IDX.record(int(q["id"][0]))
                txt = engine.write_input(rec["design"], zoning="score")
                return self._send(txt.encode(), ctype="text/plain; charset=utf-8")
            return self._send({"error": "not found"}, 404)
        except Exception as e:  # noqa
            return self._send({"error": str(e), "trace": traceback.format_exc()[-600:]}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            if u.path == "/api/ask":
                jid = start_job(body["text"], int(body.get("wl", 351)), body.get("zoning", "n200_d0.15"))
                return self._send({"job": jid})
            if u.path == "/api/autopilot":
                return self._send(autopilot_start(int(body.get("wl", 351)), body.get("layers", "Au,Al"), int(body.get("rounds", 4))))
            if u.path == "/api/check":
                d = optimize.finalize(body["design"]) if "pulse" not in body["design"] else body["design"]
                return self._send({"violations": engine.check_design(d)})
            return self._send({"error": "not found"}, 404)
        except Exception as e:  # noqa
            return self._send({"error": str(e), "trace": traceback.format_exc()[-600:]}, 500)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    os.chdir(HERE)
    print(f"Fusion Cockpit on http://localhost:{a.port}  (LLM backend: {agent.llm_backend()})")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
