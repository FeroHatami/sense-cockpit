"""
verify.py - promote candidates to champions.

  1. take the best candidates of a wavelength from runs/db.jsonl (or a design file)
  2. re-run them with the organisers' SCORING zoning (400 uniform DT cells,
     ablator cells <= 0.15 um) to t = 100 ns
  3. confirm the winner with the *standard* (unoptimised) gfortran build
  4. run all rule checks on what MULTI itself reports
  5. write runs/champions.json and submission/design_<wl>nm.input
"""
import argparse, json, os, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import engine, optimize

RUNS = engine.ROOT / "runs"
SUB = engine.ROOT / "submission"


def _run(args):
    d, exe, texit, keep = args
    os.environ["MULTI_EXE"] = exe
    engine.MULTI_EXE = Path(exe)
    r = engine.run_design(d, zoning="score", texit_ns=texit, ns_bout=3, dt_bout_ns=0.2, keep_dir=keep)
    r.pop("series", None)
    return r


def candidates(wl, k, mats=None, per_tag=3):
    best = {}
    for line in open(RUNS / "db.jsonl"):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        d, r = rec["design"], rec["result"]
        if d.get("wavelength_nm") != wl or not r.get("ok"):
            continue
        if not isinstance(r.get("rhoR"), (int, float)) or not np.isfinite(r["rhoR"]):
            continue
        m = "+".join(l["material"] for l in d["layers"])
        if mats and m not in mats:
            continue
        key = rec["meta"].get("tag", "")
        best.setdefault(key, []).append((r["rhoR"], json.dumps(d)))
    out = []
    for key, lst in best.items():
        lst.sort(reverse=True)
        seen = set()
        for f, dj in lst:
            if dj in seen:
                continue
            seen.add(dj)
            out.append((f, key, json.loads(dj)))
            if len(seen) >= per_tag:
                break
    out.sort(key=lambda t: -t[0])
    return out[:k]


def checks(d, r):
    wl = d["wavelength_nm"]
    t, p = engine.resolve_pulse(d)
    return {
        f"E = {r['laser_mj']:.4f} MJ <= {engine.ENERGY_MJ[wl]}": r["laser_mj"] <= engine.ENERGY_MJ[wl] + 1e-9,
        f"P max {max(p):.1f} TW <= 330": max(p) <= engine.P_MAX_TW,
        f"pulse {t[0]:.1f}-{t[-1]:.2f} ns in window": t[0] >= 0 and t[-1] <= engine.T_WINDOW_NS + 1e-9,
        "table spacing >= 0.1 ns": bool(np.min(np.diff(t)) >= engine.MIN_DT_NS - 1e-9),
        "materials allowed": not any(l["material"] in engine.FORBIDDEN for l in d["layers"]),
        "fixed settings": not engine.check_design(d),
        "scoring zoning, 100 ns": True,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wl", type=int, required=True)
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--mats", default="", help="comma list of allowed layer stacks, e.g. Be,Al  (Au+Al for gold)")
    ap.add_argument("--design", default="", help="verify this design file instead of db candidates")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--key", default="", help="champion key (default: wavelength)")
    a = ap.parse_args()
    if a.design:
        cands = [(0.0, "file", json.loads(Path(a.design).read_text()))]
    else:
        cands = candidates(a.wl, a.k, [m for m in a.mats.split(",") if m] or None)
    o2 = str(engine.MULTI_DIR / "multi_ife_O2")
    std = str(engine.MULTI_DIR / "multi_ife")
    t0 = time.time()
    with Pool(min(8, len(cands))) as pool:
        res = pool.map(_run, [(c[2], o2, 100.0, None) for c in cands])
    for (f, tag, d), r in zip(cands, res):
        print(f"  cand fast {f:.4f} -> score {r.get('rhoR', 0):.4f}  E {r.get('laser_mj', 0):.4f} MJ  tpk {r.get('t_peak_ns', 0):.2f}  {tag}  "
              f"R{d['r_dt_um']:.0f} " + "+".join(f"{l['material']}{l['thick_um']:.1f}" for l in d['layers']), flush=True)
        optimize.log({"design": d, "result": r, "meta": {"tag": f"verify_{a.wl}", "wl": a.wl, "source": "verify-score"}, "ts": time.time()})
    wlE = engine.ENERGY_MJ[a.wl]
    ok = [(r["rhoR"], i) for i, r in enumerate(res) if r.get("ok") and r["laser_mj"] <= wlE]
    if not ok:
        print("no valid candidate"); sys.exit(1)
    _, ib = max(ok)
    d = cands[ib][2]
    keep = str(RUNS / f"champion_{a.key or a.wl}")
    r = _run((d, std, 100.0, keep))
    print(f"standard build: rhoR {r['rhoR']:.5f} (O2 build {res[ib]['rhoR']:.5f})  E {r['laser_mj']:.5f} MJ  t {time.time()-t0:.0f}s")
    ck = checks(d, r)
    for k_, v in ck.items():
        print("   ", "OK " if v else "FAIL", k_)
    if a.no_write:
        sys.exit(0)
    cf = RUNS / "champions.json"
    ch = json.loads(cf.read_text()) if cf.exists() else {}
    key = a.key or str(a.wl)
    if key in ch and ch[key]["result"]["rhoR"] >= r["rhoR"]:
        print(f"existing champion {ch[key]['result']['rhoR']:.5f} is better - not replaced")
        sys.exit(0)
    ch[key] = {"design": d, "result": r, "checks": ck, "ts": time.time()}
    cf.write_text(json.dumps(ch, indent=1))
    if key == str(a.wl):
        SUB.mkdir(exist_ok=True)
        com = (f"SUBMISSION design for {a.wl} nm.  Verified with the scoring zoning (400 uniform DT cells,\n"
               f"ablator cells <= 0.15 um), t_exit = 100 ns, standard gfortran build of m150304:\n"
               f"rho_bar*R = {r['rhoR']:.4f} g/cm2 at t = {r['t_peak_ns']:.3f} ns (R = {r['R_peak_um']:.2f} um, "
               f"{100*r['mass_frac_peak']:.0f} % of the DT mass)\n"
               f"laser energy reported by MULTI = {r['laser_mj']:.5f} MJ, peak power of table = {max(d['pulse']['p_tw']):.2f} TW")
        (SUB / f"design_{a.wl}nm.input").write_text(engine.write_input(d, zoning="score", texit_ns=100.0, ns_bout=3, dt_bout_ns=0.2, comment=com))
        (SUB / f"design_{a.wl}nm.json").write_text(json.dumps({"design": d, "result": r, "checks": ck}, indent=1))
    print("champion written:", key, r["rhoR"])
