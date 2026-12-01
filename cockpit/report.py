"""report.py - print the final results table and the efficiency-study summary (no MULTI runs)."""
import json
import engine

RUNS = engine.ROOT / "runs"
ch = json.loads((RUNS / "champions.json").read_text())
print("wl | rhoR | E_laser | budget | absorbed | abs% | rhoR/MJ laser | rhoR/MJ abs | alpha | t_peak | Ppeak_rep | target | checks_ok")
for wl in ("351", "527", "1053"):
    if wl not in ch:
        print(wl, "MISSING")
        continue
    d, r = ch[wl]["design"], ch[wl]["result"]
    lay = " + ".join(f"{l['material']} {l['thick_um']:.1f}" for l in d["layers"])
    print(f"{wl} | {r['rhoR']:.4f} | {r['laser_mj']:.4f} | {engine.ENERGY_MJ[int(wl)]} | {r['absorbed_mj']:.3f} | "
          f"{100 * r['absorbed_mj'] / r['laser_mj']:.0f} | {r['rhoR'] / r['laser_mj']:.3f} | {r['rhoR'] / r['absorbed_mj']:.2f} | "
          f"{r['alpha_at_peak']:.2f} | {r['t_peak_ns']:.2f} | {r.get('p_peak_tw_reported', 0):.1f} | R {d['r_dt_um']:.0f} um, {lay} | "
          f"{all(ch[wl]['checks'].values())} | rho_mean {r['rho_mean_peak']:.0f} | mDT {r['m_dt_mg']:.4f} mg | zoning {r['zoning']} | "
          f"pulse {d['pulse_params']}")
    bad = [k for k, v in ch[wl]["checks"].items() if not v]
    if bad:
        print("   FAILED CHECKS:", bad)
p = RUNS / "efficiency_study.json"
if p.exists():
    print("\nefficiency study (near-scoring zoning n200_d0.15)")
    for row in json.loads(p.read_text()):
        a = row["absorbed_mj"] or 0
        l = row["laser_mj"] or 0
        print(f"{row['wl']:5d} cap {row['e_cap_mj']:.2f} MJ  rhoR {row['rhoR']:.3f}  laser {l:.3f}  abs {a:.3f} ({100 * a / l if l else 0:.0f} %)  "
              f"alpha {row['alpha'] if row['alpha'] is not None else float('nan'):.2f}  rhoR/MJ {row['rhoR'] / l if l else 0:.3f}")
