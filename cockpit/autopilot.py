"""
autopilot.py - the closed design loop of the Fusion Cockpit.

Three components, combined:
  1. MEMORY     every MULTI-IFE run ever made (runs/db.jsonl) and the logbook
  2. SURROGATE  a Gaussian-process model of rho*R around the best design (mean and uncertainty), re-fitted every round
                on all scoring-fidelity runs of the same wavelength and layer stack
  3. CRITIC     an LLM (or an offline rule) that reads each round's outcome and sets the search radius and the
                exploration weight for the next round, and writes the logbook entry

Every proposed design passes the guard (engine.check_design) and is then run with the unmodified MULTI-IFE.
The surrogate never replaces MULTI: it only decides which designs are worth a real run.

  cd cockpit && ../.venv/bin/python autopilot.py --wl 1053 --layers Au,Al,Au --rounds 4
"""
from __future__ import annotations
import argparse, json, time
from multiprocessing import Pool
import numpy as np
import agent, engine, optimize

RUNS = engine.ROOT / "runs"
FID = ("n200_d0.15", "score")


def stack_of(d):
    return ",".join(l["material"] for l in d["layers"])


def load(wl: int, layers: list[str], space: dict):
    X, y, D = [], [], []
    want = ",".join(layers)
    for line in open(RUNS / "db.jsonl"):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        d, r = rec["design"], rec["result"]
        if d.get("wavelength_nm") != wl or not r.get("ok") or r.get("zoning") not in FID:
            continue
        if stack_of(d) != want or d.get("pulse_params", {}).get("shape") != "kidder":
            continue
        f = r.get("rhoR")
        if not isinstance(f, (int, float)) or not np.isfinite(f):
            continue
        X.append(optimize.design_to_x(d, space))
        y.append(f)
        D.append(d)
    return np.array(X), np.array(y), D


class Surrogate:
    """Gaussian-process regression (RBF kernel) on the runs nearest to the current best design.
    Far from data it falls back to the local mean with a large uncertainty, so it cannot invent optimistic
    extrapolations; the length scale is chosen by leave-one-out error, which is also the reported accuracy."""

    def __init__(self, X, y, x_best, n_local=400, rng=None):
        dist = np.linalg.norm(X - x_best, axis=1)
        idx = np.argsort(dist)[:n_local]
        self.Xl, self.yl = X[idx], y[idx]
        self.m0, self.v0 = float(self.yl.mean()), float(self.yl.var() + 1e-9)
        self.mu, self.sd = self.Xl.mean(0), np.ones(X.shape[1])
        d2 = ((self.Xl[:, None, :] - self.Xl[None, :, :]) ** 2).sum(-1)
        best = None
        for ell in (0.03, 0.05, 0.08, 0.12, 0.2, 0.35):
            for noise in (1e-3, 1e-2, 5e-2):
                K = np.exp(-d2 / (2 * ell ** 2 * X.shape[1])) + noise * np.eye(len(d2))
                Ki = np.linalg.inv(K)
                r = self.yl - self.m0
                loo = (Ki @ r) / np.diag(Ki)                  # leave-one-out residuals
                err = float(np.abs(loo).mean())
                if best is None or err < best[0]:
                    best = (err, ell, noise, Ki, loo)
        self.cv_mae, self.ell, self.noise, self.Ki, loo = best
        self.cv_r2 = float(1 - (loo ** 2).sum() / ((self.yl - self.m0) ** 2).sum())
        self.alpha = self.Ki @ (self.yl - self.m0)
        self.n = X.shape[1]

    def predict(self, X):
        d2 = ((X[:, None, :] - self.Xl[None, :, :]) ** 2).sum(-1)
        k = np.exp(-d2 / (2 * self.ell ** 2 * self.n))
        m = self.m0 + k @ self.alpha
        v = np.clip(1.0 - np.einsum("ij,jk,ik->i", k, self.Ki, k), 1e-9, None) * self.v0
        return m, np.sqrt(v)


def propose(sur, X, y, radius, kappa, batch, rng, n_cand=6000):
    top = X[np.argsort(-y)[:6]]
    centres = top[rng.integers(0, len(top), n_cand)]
    C = np.clip(centres + rng.normal(0, radius, centres.shape), 0, 1)
    m, s = sur.predict(C)
    acq = m + kappa * s
    order, chosen = np.argsort(-acq), []
    for i in order:
        if all(np.linalg.norm(C[i] - C[j]) > 0.35 * radius * np.sqrt(C.shape[1]) for j in chosen):
            chosen.append(i)
        if len(chosen) >= batch:
            break
    return C[chosen], m[chosen], s[chosen]


def critic(summary: dict, radius: float, kappa: float):
    """LLM critic: returns (radius, kappa, note). Falls back to a fixed rule without an LLM."""
    sysmsg = ("You are the critic of an autonomous inertial-fusion design loop. Each round a surrogate model proposes "
              "designs and the MULTI-IFE code runs them. Figure of merit: areal density rho*R (g/cm2), higher is better. "
              "The landscape has cliffs (shock mistiming), so large steps usually fail. Decide the next round's search radius "
              "(0.008-0.06, unit-cube standard deviation: shrink it when the error on new runs is large or new runs "
              "are far below the best; widen it only when the surrogate is accurate and the search is stuck) and the "
              "exploration weight kappa (0-2). Reply with JSON only: "
              '{"radius": number, "kappa": number, "note": "one or two sentences for the physicist\'s logbook"}')
    out = agent.llm(sysmsg, json.dumps(summary))
    j = agent._extract_json(out) if out else None
    try:
        if j:
            return (float(np.clip(j["radius"], 0.008, 0.06)), float(np.clip(j["kappa"], 0.0, 2.0)),
                    str(j.get("note", ""))[:400], agent.llm_backend())
    except Exception:
        pass
    r = radius * (1.0 if summary["improved"] else 0.7)
    return float(np.clip(r, 0.008, 0.06)), kappa, "offline rule: radius kept after an improvement, shrunk otherwise.", "offline"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wl", type=int, required=True)
    ap.add_argument("--layers", default="Au,Al")
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--batch", type=int, default=24)
    ap.add_argument("--radius", type=float, default=0.025)
    ap.add_argument("--kappa", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--texit", type=float, default=22.0)
    ap.add_argument("--seed", type=int, default=5)
    a = ap.parse_args()
    layers = a.layers.split(",")
    optimize.FINE = True
    space = optimize.make_space(layers, "kidder")
    rng = np.random.default_rng(a.seed)
    tag = f"autopilot_{a.wl}_{''.join(layers)}"
    radius, kappa, notes, hist = a.radius, a.kappa, [], []
    X, y, _ = load(a.wl, layers, space)
    if len(y) < 150:
        raise SystemExit(f"only {len(y)} scoring-fidelity runs for {a.wl} nm {layers}: run a campaign first")
    start_best, n_runs = float(y.max()), 0
    print(f"[{tag}] memory: {len(y)} runs, best {start_best:.4f}", flush=True)
    for rnd in range(1, a.rounds + 1):
        X, y, _ = load(a.wl, layers, space)
        best_before = float(y.max())
        sur = Surrogate(X, y, X[int(np.argmax(y))], rng=rng)
        C, m, s = propose(sur, X, y, radius, kappa, a.batch, rng)
        jobs = []
        for c, mi, si in zip(C, m, s):
            d = optimize.x_to_design(c, space, layers, a.wl, "kidder")
            if engine.check_design(d):          # guard
                continue
            jobs.append((d, "n200_d0.15", a.texit, {"tag": tag, "wl": a.wl, "source": "autopilot", "round": rnd,
                                                    "pred": float(mi), "pred_sd": float(si)}))
        with Pool(a.workers) as pool:
            recs = pool.map(optimize._eval, jobs)
        act, prd = [], []
        for rec in recs:
            optimize.log(rec)
            if rec["result"].get("ok"):
                act.append(rec["result"]["rhoR"])
                prd.append(rec["meta"]["pred"])
        n_runs += len(recs)
        act, prd = np.array(act), np.array(prd)
        best_round = float(act.max()) if len(act) else 0.0
        summary = {"round": rnd, "wavelength_nm": a.wl, "layers": layers, "runs_in_memory": int(len(y)),
                   "best_before": round(best_before, 4), "best_this_round": round(best_round, 4),
                   "improved": bool(best_round > best_before + 1e-4),
                   "surrogate_cv_r2": round(sur.cv_r2, 3), "surrogate_cv_mae": round(sur.cv_mae, 4),
                   "mean_abs_error_on_new_runs": round(float(np.abs(act - prd).mean()), 4) if len(act) else None,
                   "mean_predicted": round(float(prd.mean()), 4) if len(prd) else None,
                   "mean_actual": round(float(act.mean()), 4) if len(act) else None,
                   "failed_runs": int(len(recs) - len(act)), "radius": round(radius, 4), "kappa": kappa}
        radius, kappa, note, who = critic(summary, radius, kappa)
        summary.update(next_radius=round(radius, 4), next_kappa=kappa, critic=who, note=note)
        hist.append(summary)
        with open(RUNS / "autopilot_progress.jsonl", "a") as f:
            f.write(json.dumps({**summary, "tag": tag, "ts": time.time()}) + "\n")
        notes.append(note)
        print(f"[{tag}] round {rnd}: best {best_before:.4f} -> {max(best_before, best_round):.4f}  "
              f"cvR2 {sur.cv_r2:.2f}  err {summary['mean_abs_error_on_new_runs']}  fail {summary['failed_runs']}  "
              f"next radius {radius:.3f} kappa {kappa:.1f} ({who}) | {note}", flush=True)
    X, y, _ = load(a.wl, layers, space)
    end_best = float(y.max())
    verdict = (f"{'SUPPORTED' if end_best > start_best + 1e-4 else 'REFUTED'} - {a.rounds} rounds, {n_runs} MULTI runs: best rho*R "
               f"{start_best:.4f} -> {end_best:.4f} g/cm2 (near-scoring zoning). Surrogate cross-validated R2 "
               f"{hist[-1]['surrogate_cv_r2']:.2f}, mean error on new runs {hist[-1]['mean_abs_error_on_new_runs']} g/cm2. "
               f"Critic ({hist[-1]['critic']}): {notes[-1]}")
    with open(RUNS / "logbook.jsonl", "a") as f:
        f.write(json.dumps({"wl": a.wl, "author": "autopilot (memory + surrogate + critic)",
                            "hypothesis": f"A surrogate fitted on all {len(y) - n_runs} earlier {a.wl} nm {'+'.join(layers)} runs can "
                                          f"find a better design than the best one in memory.",
                            "n_runs": n_runs, "verdict": verdict, "tag": tag, "ts": time.time(), "rounds": hist}) + "\n")
    print("DONE", verdict, flush=True)
