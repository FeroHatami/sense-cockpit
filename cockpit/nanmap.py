"""nanmap.py - how close are the gold-coated champions to MULTI's first-step NaN failure?
Short runs (0.3 ns) at scoring zoning of slightly perturbed copies; counts non-finite results."""
import json, math, sys
from multiprocessing import Pool
import numpy as np
import agent, engine

def run(a):
    d, lab = a
    try:
        r = engine.run_design(d, zoning="score", texit_ns=0.3, ns_bout=2, dt_bout_ns=0.1)
        f = r.get("rhoR")
        return lab, bool(isinstance(f, float) and math.isfinite(f))
    except Exception as e:
        return lab, False

if __name__ == "__main__":
    ch = json.loads((engine.ROOT / "runs/champions.json").read_text())
    rng = np.random.default_rng(3)
    jobs = []
    for wl in sys.argv[1:] or ("1053", "527"):
        base = ch[wl]["design"]
        jobs.append((agent.edit(base, {}), (wl, "exact")))
        for i in range(24):
            jobs.append((agent.edit(base, {"r_dt_um": base["r_dt_um"] + float(rng.normal(0, 0.05))}), (wl, "R +-0.05um")))
        for i in range(24):
            ch_ = {f"layers.{k}.thick_um": l["thick_um"] * float(1 + 0.002 * rng.normal()) for k, l in enumerate(base["layers"])}
            jobs.append((agent.edit(base, ch_), (wl, "thick +-0.2%")))
        pk = base["pulse_params"].get("p_picket")
        if pk:
            for f in (0.0, 0.25, 0.5):
                for i in range(12):
                    c = {"r_dt_um": base["r_dt_um"] + float(rng.normal(0, 0.05)), "pulse_params.p_picket": pk * f}
                    jobs.append((agent.edit(base, c), (wl, f"picket x{f} + R jitter")))
        if len(base["layers"]) == 3:
            for i in range(12):
                d = agent.edit(base, {"r_dt_um": base["r_dt_um"] + float(rng.normal(0, 0.05))})
                d["layers"] = d["layers"][:2]
                jobs.append((d, (wl, "coat removed + R jitter")))
    with Pool(8) as pool:
        res = pool.map(run, jobs)
    tab = {}
    for lab, ok in res:
        t = tab.setdefault(lab, [0, 0]); t[0] += ok; t[1] += 1
    for lab, (ok, n) in tab.items():
        print(f"{lab[0]:>5} {lab[1]:28s} finite {ok}/{n}", flush=True)
