"""scan.py - broad random (Sobol-like) exploration; every run is logged to runs/db.jsonl"""
import argparse, json, time
from multiprocessing import Pool
import numpy as np
import engine, optimize

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wl", type=int, default=351)
    ap.add_argument("--layers", default="Be")
    ap.add_argument("--n", type=int, default=800)
    ap.add_argument("--tag", default="scan")
    ap.add_argument("--zoning", default="fast")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--texit", type=float, default=40.0)
    ap.add_argument("--family", default="ramp")
    a = ap.parse_args()
    layers = [s for s in a.layers.split(",") if s]
    space = optimize.make_space(layers, a.family)
    rng = np.random.default_rng(a.seed)
    X = rng.uniform(0, 1, (a.n, len(space)))
    jobs = [(optimize.x_to_design(x, space, layers, a.wl, a.family), a.zoning, a.texit,
             {"tag": a.tag, "wl": a.wl, "source": "random-scan", "family": a.family}) for x in X]
    t0 = time.time()
    best = 0
    with Pool(8) as pool:
        for i, rec in enumerate(pool.imap_unordered(optimize._eval, jobs, chunksize=4)):
            optimize.log(rec)
            best = max(best, rec["result"].get("rhoR", 0))
            if i % 100 == 99:
                print(i + 1, "best", round(best, 4), "t", round(time.time() - t0), flush=True)
