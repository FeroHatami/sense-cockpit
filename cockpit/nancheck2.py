import numpy as np, engine
out = engine.read_fort10(engine.ROOT / "runs/nancheck/fort.10")
print(list(out.keys()), list(out["dyn"].keys())[:40])
t = None
for k, v in out["dyn"].items():
    a = np.asarray(v, float)
    if a.ndim >= 1 and len(a) > 3:
        bad = ~np.isfinite(a.reshape(len(a), -1)).all(axis=1)
        if bad.any():
            print(k, "first non-finite record", int(np.argmax(bad)), "of", len(a))
tt = np.asarray(out["dyn"].get("TIME", out.get("time")))
print("times around:", tt[:3], tt[-3:])
