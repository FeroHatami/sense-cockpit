"""p5.py - idea test: thin high-Z (gold) outer coating to raise collisional absorption, most useful at long wavelength.
Champion targets, pulse unchanged, outer Au thickness scanned."""
import copy, json
from multiprocessing import Pool
import engine, optimize

if __name__ == "__main__":
    ch = json.loads((engine.ROOT / "runs/champions.json").read_text())
    jobs, labs = [], []
    for wl in ("1053", "527", "351"):
        base = ch[wl]["design"]
        for th in (0.0, 0.15, 0.3, 0.6, 1.2, 2.5):
            d = copy.deepcopy(base)
            d.pop("_x", None)
            if th > 0:
                d["layers"].append({"material": "Au", "thick_um": th})
            jobs.append((d, "n200_d0.15", 22.0, {"tag": "idea_outer_Au", "wl": int(wl), "source": "probe", "outer_au_um": th}))
            labs.append((wl, th))
    with Pool(6) as pool:
        recs = pool.map(optimize._eval, jobs)
    for (wl, th), r in zip(labs, recs):
        optimize.log(r)
        x = r["result"]
        print(f"{wl} nm outer Au {th:4.2f} um: rhoR {x.get('rhoR', 0):.4f}  laser {x.get('laser_mj', 0):.3f}  absorbed {x.get('absorbed_mj', 0):.3f}"
              f"  alpha {x.get('alpha_at_peak', 0):.2f}  tpk {x.get('t_peak_ns', 0):.2f}  {x.get('error', '')}", flush=True)
