"""
optimize.py - parallel black-box optimisation of target + pulse with MULTI-IFE.

  * search space  : physics-motivated parameters (see SPACE), all inside the
                    hackathon parameter list by construction
  * optimiser     : CMA-ES (own numpy implementation) with restarts,
                    evaluated in parallel on all cores
  * bookkeeping   : every single MULTI run is appended to runs/db.jsonl, the
                    cockpit reads that file live

usage:  python optimize.py --wl 351 --tag be_only --layers Be --evals 2000
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import engine

DB = engine.ROOT / "runs" / "db.jsonl"
P_CAP = 327.0          # 1 % below the 330 TW technical limit
E_MARGIN = 0.997       # use 99.7 % of the budget (MULTI's own quadrature must stay below)

# name: (lo, hi, log?)
SPACES = {
    # generic foot + power-law ramp + flat top
    "ramp": {
        "r_dt_um":  (150.0, 3000.0, True),
        "p_foot":   (0.05, 150.0, True),
        "t_foot":   (0.3, 12.0, False),
        "d_ramp":   (0.3, 12.0, False),     # t_ramp = t_foot + d_ramp
        "k":        (0.3, 6.0, True),
        "p_main":   (30.0, P_CAP, True),
        "p_picket": (0.0, 1.0, False),      # fraction: <0.15 -> no picket, else log-scaled power
        "p_step":   (0.0, 1.0, False),      # fraction: <0.15 -> no step
        "f_step":   (0.1, 0.9, False),      # step position inside the foot
        "e_frac":   (0.5, 1.0, False),      # fraction of the energy budget used
    },
    # Kidder-type isentropic drive of a solid sphere
    "kidder": {
        "r_dt_um":  (120.0, 2500.0, True),
        "p_foot":   (0.02, 100.0, True),
        "t0":       (0.2, 8.0, False),
        "d_tc":     (1.0, 16.0, False),     # tc = t0 + d_tc (may lie beyond the window)
        "q":        (0.5, 5.0, True),
        "p_main":   (20.0, P_CAP, True),
        "p_picket": (0.0, 1.0, False),
        "e_frac":   (0.3, 1.0, False),
    },
    # free-form: 8 log-power knots
    "knots": dict(
        [("r_dt_um", (120.0, 2500.0, True)), ("t_end", (2.0, 14.9, False))]
        + [(f"lp{i}", (-1.5, 2.5146, False)) for i in range(8)]
    ),
}
TH_RANGE = (1.0, 500.0, True)
# thickness ranges used for scoring-fidelity searches (cells <= 0.15 um -> keep layers affordable)
TH_FINE = {"Au": (1.0, 40.0, True), "Al": (4.0, 150.0, True), "Be": (4.0, 150.0, True)}
TH_COAT = (0.3, 20.0, True)
TH_OVER = (0.3, 2.0, True)
FINE = False
E_FRAC_MAX = 1.0       # < 1: equal-energy comparison studies (cap on the usable budget fraction)


def make_space(layers: list[str], family: str = "ramp") -> dict:
    sp = dict(SPACES[family])
    for i, m in enumerate(layers):
        if i >= 2 and m == "Au":          # thin high-Z outer coating (absorption booster)
            sp[f"th{i}_{m}"] = TH_COAT
        elif i >= 3 and m == "Al":        # thin low-Z overcoat: the laser first meets Al, not solid gold
            sp[f"th{i}_{m}"] = TH_OVER
        else:
            sp[f"th{i}_{m}"] = TH_FINE[m] if FINE else TH_RANGE
    if "e_frac" in sp and E_FRAC_MAX < 1.0:
        sp["e_frac"] = (0.3 * E_FRAC_MAX, E_FRAC_MAX, False)
    return sp


def x_to_design(x01: np.ndarray, space: dict, layers: list[str], wl: int, family: str = "ramp") -> dict:
    v = {}
    for xi, (name, (lo, hi, lg)) in zip(x01, space.items()):
        xi = float(np.clip(xi, 0.0, 1.0))
        v[name] = float(lo * (hi / lo) ** xi) if lg else float(lo + (hi - lo) * xi)
    if family == "knots":
        pp = {"shape": "knots", "t_end": v["t_end"], "logp": [v[f"lp{i}"] for i in range(8)], "e_frac": 1.0}
        d = {"wavelength_nm": wl, "r_dt_um": round(v["r_dt_um"], 3),
             "layers": [{"material": m, "thick_um": round(v[f"th{i}_{m}"], 3)} for i, m in enumerate(layers)],
             "pulse_params": pp, "_x": [round(float(np.clip(a, 0, 1)), 6) for a in x01], "_family": family}
        return finalize(d)
    if family == "kidder":
        pp = {"shape": "kidder", "p_foot": v["p_foot"], "t0": v["t0"], "tc": v["t0"] + v["d_tc"],
              "q": v["q"], "p_main": max(v["p_main"], v["p_foot"])}
    else:
        t_foot = v["t_foot"]
        t_ramp = min(t_foot + v["d_ramp"], 14.5)
        pp = {"p_foot": v["p_foot"], "t_foot": t_foot, "t_ramp": t_ramp, "k": v["k"],
              "p_main": max(v["p_main"], v["p_foot"])}
        if v["p_step"] > 0.15:
            f = (v["p_step"] - 0.15) / 0.85
            pp["p_step"] = float(v["p_foot"] * (pp["p_main"] / v["p_foot"]) ** f)
            pp["t_step"] = float(0.3 + v["f_step"] * (t_foot - 0.6))
    if v["p_picket"] > 0.15:
        f = (v["p_picket"] - 0.15) / 0.85
        pp["p_picket"] = float(v["p_foot"] * (P_CAP / v["p_foot"]) ** f)
    pp["e_frac"] = v["e_frac"]
    d = {
        "wavelength_nm": wl,
        "r_dt_um": round(v["r_dt_um"], 3),
        "layers": [{"material": m, "thick_um": round(v[f"th{i}_{m}"], 3)} for i, m in enumerate(layers)],
        "pulse_params": pp,
        "_x": [round(float(np.clip(a, 0, 1)), 6) for a in x01],
        "_family": family,
    }
    return finalize(d)


def finalize(d: dict) -> dict:
    """Turn pulse_params into an explicit table (so the design is self-contained)."""
    from pulse import build_pulse
    wl = int(d["wavelength_nm"])
    pp = d["pulse_params"]
    t, p = build_pulse(pp, engine.ENERGY_MJ[wl] * pp.get("e_frac", 1.0), margin=E_MARGIN)
    p = [min(x, P_CAP) for x in p]
    d = dict(d)
    d["pulse"] = {"t_ns": t, "p_tw": p}
    return d


def _eval(args):
    design, zoning, texit, meta = args
    try:
        r = engine.run_design(design, zoning=zoning, texit_ns=texit, timeout_s=240)
    except Exception as ex:  # noqa
        r = {"ok": False, "error": repr(ex), "rhoR": 0.0}
    r.pop("series", None)
    f = r.get("rhoR", 0.0)
    if not (isinstance(f, (int, float)) and math.isfinite(f)):      # MULTI blew up: count as a failed run
        r = {"ok": False, "error": "non-finite result", "rhoR": 0.0, "laser_mj": r.get("laser_mj")}
    return {"design": design, "result": r, "meta": meta, "ts": time.time()}


def log(rec: dict):
    DB.parent.mkdir(exist_ok=True)
    with open(DB, "a") as f:
        f.write(json.dumps(rec) + "\n")


class CMA:
    """Minimal CMA-ES (maximisation) on the unit cube."""

    def __init__(self, x0, sigma, lam, rng):
        n = len(x0)
        self.n, self.lam, self.rng = n, lam, rng
        self.mean = np.array(x0, float)
        self.sigma = sigma
        self.mu = lam // 2
        w = np.log(self.mu + 0.5) - np.log(np.arange(1, self.mu + 1))
        self.w = w / w.sum()
        self.mueff = 1.0 / (self.w ** 2).sum()
        self.cc = (4 + self.mueff / n) / (n + 4 + 2 * self.mueff / n)
        self.cs = (self.mueff + 2) / (n + self.mueff + 5)
        self.c1 = 2 / ((n + 1.3) ** 2 + self.mueff)
        self.cmu = min(1 - self.c1, 2 * (self.mueff - 2 + 1 / self.mueff) / ((n + 2) ** 2 + self.mueff))
        self.damps = 1 + 2 * max(0, math.sqrt((self.mueff - 1) / (n + 1)) - 1) + self.cs
        self.pc = np.zeros(n)
        self.ps = np.zeros(n)
        self.C = np.eye(n)
        self.chin = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
        self.gen = 0

    def ask(self):
        self.D2, self.B = np.linalg.eigh(self.C)
        self.D = np.sqrt(np.maximum(self.D2, 1e-20))
        z = self.rng.standard_normal((self.lam, self.n))
        y = z @ np.diag(self.D) @ self.B.T
        x = self.mean + self.sigma * y
        # reflect at the bounds
        x = np.abs(x)
        x = 1 - np.abs(1 - x)
        return np.clip(x, 0, 1)

    def tell(self, xs, fs):
        idx = np.argsort(-np.asarray(fs))[: self.mu]
        old = self.mean.copy()
        ysel = (xs[idx] - old) / self.sigma
        self.mean = old + self.sigma * (self.w @ ysel)
        ymean = self.w @ ysel
        invsqrt = self.B @ np.diag(1 / self.D) @ self.B.T
        self.ps = (1 - self.cs) * self.ps + math.sqrt(self.cs * (2 - self.cs) * self.mueff) * invsqrt @ ymean
        hs = np.linalg.norm(self.ps) / math.sqrt(1 - (1 - self.cs) ** (2 * (self.gen + 1))) / self.chin < 1.4 + 2 / (self.n + 1)
        self.pc = (1 - self.cc) * self.pc + hs * math.sqrt(self.cc * (2 - self.cc) * self.mueff) * ymean
        rank = (ysel.T * self.w) @ ysel
        self.C = (1 - self.c1 - self.cmu) * self.C + self.c1 * (np.outer(self.pc, self.pc) + (1 - hs) * self.cc * (2 - self.cc) * self.C) + self.cmu * rank
        self.C = (self.C + self.C.T) / 2
        self.sigma *= math.exp((self.cs / self.damps) * (np.linalg.norm(self.ps) / self.chin - 1))
        self.sigma = float(np.clip(self.sigma, 1e-4, 0.5))
        self.gen += 1


def design_to_x(design: dict, space: dict):
    """Unit-cube vector of an existing design (robust against changed ranges)."""
    pp = design.get("pulse_params", {})
    v = {"r_dt_um": design["r_dt_um"]}
    for i, l in enumerate(design["layers"]):
        v[f"th{i}_{l['material']}"] = l["thick_um"]
    for k in ("p_foot", "t0", "q", "p_main", "e_frac", "t_foot", "k", "t_end"):
        if k in pp:
            v[k] = pp[k]
    if "tc" in pp:
        v["d_tc"] = pp["tc"] - pp["t0"]
    if "t_ramp" in pp:
        v["d_ramp"] = pp["t_ramp"] - pp["t_foot"]
    if "logp" in pp:
        for i, a in enumerate(pp["logp"]):
            v[f"lp{i}"] = a
    if pp.get("p_picket", 0) > pp.get("p_foot", 1e9):
        v["p_picket"] = 0.15 + 0.85 * math.log(pp["p_picket"] / pp["p_foot"]) / math.log(P_CAP / pp["p_foot"])
    return seed_x(space, v)


def seed_x(space: dict, values: dict) -> np.ndarray:
    """Unit-cube vector from physical values (missing -> 0.5; picket/step default off)."""
    x = []
    for name, (lo, hi, lg) in space.items():
        if name not in values:
            x.append(0.0 if name in ("p_picket", "p_step") else 0.5)
            continue
        val = values[name]
        if name in ("p_picket", "p_step"):
            x.append(val)
        elif lg:
            x.append(math.log(max(val, lo) / lo) / math.log(hi / lo))
        else:
            x.append((val - lo) / (hi - lo))
    return np.clip(np.array(x), 0, 1)


def run_campaign(wl: int, layers: list[str], tag: str, evals: int, zoning: str, lam: int,
                 seed: int, texit: float, workers: int, x0=None, sigma0: float = 0.3,
                 note: str = "", family: str = "ramp", max_restarts: int = 99):
    space = make_space(layers, family)
    rng = np.random.default_rng(seed)
    n = len(space)
    best = (-1.0, None)
    done = 0
    restart = 0
    with Pool(workers) as pool:
        while done < evals:
            start = np.array(x0) if (x0 is not None and restart == 0) else rng.uniform(0.15, 0.85, n)
            es = CMA(start, sigma0 if restart == 0 else 0.3, lam, rng)
            stall = 0
            gbest = -1.0
            while done < evals:
                xs = es.ask()
                designs = [x_to_design(x, space, layers, wl, family) for x in xs]
                metas = [{"tag": tag, "wl": wl, "gen": es.gen, "restart": restart, "note": note,
                          "source": "cma-es", "family": family} for _ in designs]
                recs = pool.map(_eval, [(d, zoning, texit, m) for d, m in zip(designs, metas)])
                fs = []
                for r in recs:
                    log(r)
                    fs.append(r["result"].get("rhoR", 0.0) if r["result"].get("ok") else 0.0)
                es.tell(xs, fs)
                done += len(xs)
                fbest = max(fs)
                if fbest > best[0]:
                    best = (fbest, recs[int(np.argmax(fs))])
                if fbest > gbest * 1.002:
                    gbest = max(gbest, fbest)
                    stall = 0
                else:
                    stall += 1
                print(f"[{tag}] r{restart} gen {es.gen:3d} evals {done:5d} gen-best {fbest:7.4f} "
                      f"best {best[0]:7.4f} sigma {es.sigma:.3f}", flush=True)
                if stall >= 30 or es.sigma < 0.003:
                    break
            restart += 1
            if restart >= max_restarts:
                break
    return best


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wl", type=int, required=True)
    ap.add_argument("--layers", default="Be", help="comma list inside->outside, e.g. Al,Be ('' = bare DT)")
    ap.add_argument("--tag", default="campaign")
    ap.add_argument("--evals", type=int, default=1000)
    ap.add_argument("--zoning", default="mid")
    ap.add_argument("--lam", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--texit", type=float, default=45.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--sigma", type=float, default=0.3)
    ap.add_argument("--warm", default="", help="json file with a design to start from")
    ap.add_argument("--family", default="ramp")
    ap.add_argument("--seedvals", default="", help="json dict of physical start values")
    ap.add_argument("--restarts", type=int, default=99)
    ap.add_argument("--emax", type=float, default=1.0, help="cap on the fraction of the energy budget")
    ap.add_argument("--fine", action="store_true", help="scoring-fidelity search: restricted layer thickness ranges")
    a = ap.parse_args()
    layers = [s for s in a.layers.split(",") if s]
    if a.fine:
        FINE = True
    E_FRAC_MAX = a.emax
    x0 = None
    if a.warm:
        x0 = design_to_x(json.loads(Path(a.warm).read_text()), make_space(layers, a.family))
    if a.seedvals:
        x0 = seed_x(make_space(layers, a.family), json.loads(a.seedvals))
    b = run_campaign(a.wl, layers, a.tag, a.evals, a.zoning, a.lam, a.seed, a.texit, a.workers, x0, a.sigma,
                     family=a.family, max_restarts=a.restarts)
    print("BEST", b[0])
    print(json.dumps(b[1]["design"]))

