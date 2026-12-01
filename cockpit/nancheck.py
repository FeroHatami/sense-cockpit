"""nancheck.py - why do some gold-coated designs give NaN at scoring zoning?"""
import json, sys
import engine, verify

if __name__ == "__main__":
    c = verify.candidates(1053, 6, mats=["Au+Al+Au"])
    d = c[1][2]
    r = engine.run_design(d, zoning="score", texit_ns=100.0, ns_bout=3, dt_bout_ns=0.2, keep_dir=str(engine.ROOT / "runs/nancheck"))
    print({k: v for k, v in r.items() if k in ("rhoR", "ok", "rc", "t_end_ns", "n_records", "laser_mj", "error")})
