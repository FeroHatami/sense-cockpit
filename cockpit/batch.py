"""batch.py - run a list of hand-specified designs in parallel and print a table."""
import json, sys, time
from multiprocessing import Pool
import numpy as np
import engine, optimize

def mk(wl, r_dt, layers, pp):
    d = {"wavelength_nm": wl, "r_dt_um": r_dt,
         "layers": [{"material": m, "thick_um": t} for m, t in layers], "pulse_params": pp}
    return optimize.finalize(d)

def run(designs, zoning="fast", texit=40, tag="probe", labels=None, quiet=False):
    jobs = [(d, zoning, texit, {"tag": tag, "wl": d["wavelength_nm"], "source": "hand-probe"}) for d in designs]
    with Pool(8) as pool:
        recs = pool.map(optimize._eval, jobs)
    for i, rec in enumerate(recs):
        optimize.log(rec)
        x = rec["result"]; d = rec["design"]
        if quiet: continue
        lab = labels[i] if labels else ""
        if not x.get("ok"):
            print(lab, "FAILED", x.get("error")); continue
        print(f"{lab:38s} rhoR {x['rhoR']:7.3f} tpk {x['t_peak_ns']:6.2f} Rpk {x['R_peak_um']:6.1f} mf {x['mass_frac_peak']:.2f} "
              f"rho {x['rho_mean_peak']:7.1f} rmax {x['rho_max']:7.1f} a {x['alpha_at_peak']:5.2f} abs {x['absorbed_mj']:.2f}/{x['laser_mj']:.2f} "
              f"v {x['vimplo_max_km_s']:5.0f} Ti {x['ti_max_kev']:5.1f} fus {x['fusion_mj']:.2g} tend {d['pulse']['t_ns'][-1]:.1f}")
    return recs
