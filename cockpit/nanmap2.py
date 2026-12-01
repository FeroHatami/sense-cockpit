"""nanmap2.py - does a thin low-Z (Al) overcoat on the gold coat remove the first-step NaN failure?"""
import json, sys
from multiprocessing import Pool
import numpy as np
import agent, engine
from nanmap import run

if __name__ == "__main__":
    ch = json.loads((engine.ROOT / "runs/champions.json").read_text())
    rng = np.random.default_rng(4)
    jobs = []
    for wl in ("1053", "527"):
        base = ch[wl]["design"]
        for th in (0.3, 0.6, 1.0, 2.0):
            for i in range(24):
                d = agent.edit(base, {"r_dt_um": base["r_dt_um"] + float(rng.normal(0, 0.05))})
                d["layers"] = d["layers"] + [{"material": "Al", "thick_um": th}]
                jobs.append((d, (wl, f"Al overcoat {th} um + R jitter")))
    with Pool(8) as pool:
        res = pool.map(run, jobs)
    tab = {}
    for lab, ok in res:
        t = tab.setdefault(lab, [0, 0]); t[0] += ok; t[1] += 1
    for lab, (ok, n) in tab.items():
        print(f"{lab[0]:>5} {lab[1]:32s} finite {ok}/{n}", flush=True)
