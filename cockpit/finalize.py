"""finalize.py - verify champions for 527/1053, run the efficiency study, write the answer + README table."""
import json, subprocess, sys, time
from multiprocessing import Pool
from pathlib import Path
import agent, engine, optimize, verify

RUNS = engine.ROOT / "runs"
SUB = engine.ROOT / "submission"


def study():
    """Controlled comparison: the three champions, each re-run at reduced energy fractions,
    plus every champion target at 1.0 MJ (equal energy)."""
    ch = json.loads((RUNS / "champions.json").read_text())
    jobs, labs = [], []
    for wl in ("351", "527", "1053"):
        if wl not in ch:
            continue
        base = ch[wl]["design"]
        ef0 = base["pulse_params"].get("e_frac", 1.0)
        budget = engine.ENERGY_MJ[int(wl)]
        for e_mj in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            if e_mj > budget + 1e-9:
                continue
            d = agent.edit(base, {"pulse_params.e_frac": e_mj / budget})
            jobs.append((d, "n200_d0.15", 24.0, {"tag": "efficiency_study", "wl": int(wl), "source": "study", "e_mj": e_mj}))
            labs.append((int(wl), e_mj))
    with Pool(8) as pool:
        recs = pool.map(optimize._eval, jobs)
    rows = []
    for (wl, e), r in zip(labs, recs):
        optimize.log(r)
        x = r["result"]
        rows.append({"wl": wl, "e_cap_mj": e, "rhoR": x.get("rhoR", 0), "laser_mj": x.get("laser_mj"),
                     "absorbed_mj": x.get("absorbed_mj"), "alpha": x.get("alpha_at_peak")})
        print(rows[-1], flush=True)
    (RUNS / "efficiency_study.json").write_text(json.dumps(rows, indent=1))
    return rows


if __name__ == "__main__":
    if "verify" in sys.argv:
        for wl in (527, 1053):
            subprocess.run([sys.executable, "verify.py", "--wl", str(wl), "--k", "5", "--mats", "Au+Al"])
    study()
