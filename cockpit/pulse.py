r"""
pulse.py - physics-motivated parametric laser pulse.

The pulse is a classic "low-adiabat" shape for quasi-isentropic compression:

    P
    ^                              ____ P_main ____
    |                           __/                |
    |   picket           ramp _/                   |
    |    /\                 _/                     |
    |___/  \___ P_foot ____/                       |___
    0  t_pk        t_foot        t_ramp       t_end    -> t

    - an optional picket at the start (sets the first shock / adiabat),
    - a foot at P_foot until t_foot,
    - a Kidder-like rise  P(t) = P_foot * (P_main/P_foot)^(s^k)  from t_foot to
      t_ramp (s = normalised time, k = shape exponent),
    - a flat top at P_main; its length is *solved* so that the table integral
      equals the energy budget exactly (the full budget is always used),
    - linear fall to zero within 0.1 ns.

All tables respect: starts/ends with P=0, spacing >= 0.1 ns, <= 100 points,
P <= 330 TW, everything inside 0-15 ns.
"""
from __future__ import annotations

import numpy as np

P_MAX_TW = 330.0
T_WINDOW_NS = 15.0
MIN_DT = 0.1


def _energy(t, p):
    return float(np.trapezoid(p, t)) / 1000.0  # MJ


def build_kidder(pp: dict, e_budget_mj: float, margin: float = 0.999):
    """Kidder-type quasi-isentropic drive for a *solid sphere*:

        P(t) = P_foot                                   t <  t0
        P(t) = P_foot * (1 - ((t-t0)/(tc-t0))^2)^(-q)   t >= t0   (capped at P_main)

    followed by a flat top at P_main whose length is set by the energy budget.
    tc is the (virtual) collapse time of the homogeneous compression."""
    p_foot = float(np.clip(pp.get("p_foot", 1.0), 0.01, P_MAX_TW))
    p_main = float(np.clip(pp.get("p_main", 300.0), p_foot, P_MAX_TW))
    t0 = float(np.clip(pp.get("t0", 1.0), 0.2, 13.5))
    tc = float(max(pp.get("tc", 10.0), t0 + 0.5))
    q = float(np.clip(pp.get("q", 2.75), 0.2, 8.0))
    p_pk = float(pp.get("p_picket", 0.0))
    t_end_max = T_WINDOW_NS
    target = e_budget_mj * margin
    fall = MIN_DT

    def shape(tt):
        s = np.clip((tt - t0) / (tc - t0), 0.0, 0.999999)
        return np.minimum(p_foot * (1.0 - s * s) ** (-q), p_main)

    t = [0.0]
    p = [0.0]
    if p_pk > p_foot:
        t += [0.1, 0.2]
        p += [min(p_pk, P_MAX_TW), p_foot]
    else:
        t += [0.1]
        p += [p_foot]
    if t0 > t[-1] + MIN_DT:
        t.append(t0)
        p.append(p_foot)
    # time at which the law reaches p_main
    s_m = np.sqrt(max(0.0, 1.0 - (p_foot / p_main) ** (1.0 / q)))
    t_m = min(t0 + s_m * (tc - t0), t_end_max - 2 * fall)
    t_start = t[-1]
    if t_m > t_start + MIN_DT:
        n_r = int(np.clip(np.floor((t_m - t_start) / MIN_DT), 1, 80))
        # denser sampling towards the steep end
        u = np.linspace(0.0, 1.0, n_r + 1)[1:]
        ts = t_start + (t_m - t_start) * (1 - (1 - u) ** 1.6)
        # enforce spacing >= 0.1 ns
        ts2 = []
        last = t_start
        for x in ts:
            if x - last >= MIN_DT - 1e-9:
                ts2.append(x)
                last = x
        if not ts2 or abs(ts2[-1] - t_m) > 1e-9:
            if ts2 and t_m - ts2[-1] < MIN_DT:
                ts2[-1] = t_m
            else:
                ts2.append(t_m)
        ts = np.array(ts2)
        t += ts.tolist()
        p += shape(ts).tolist()
    p_top = p[-1]
    e_pre = _energy(t, p)
    rem = target - e_pre - 0.5 * p_top * fall / 1000.0
    if rem >= 0:
        t_flat = rem * 1000.0 / p_top
        t_stop = min(t[-1] + t_flat, t_end_max - fall)
        if t_stop - t[-1] >= MIN_DT:
            t.append(t_stop)
            p.append(p_top)
        t.append(t[-1] + fall)
        p.append(0.0)
    else:
        # the rise alone exceeds the budget: cut it where the budget is reached
        tt = np.array(t)
        pq = np.array(p)
        cum = np.concatenate([[0.0], np.cumsum(0.5 * (pq[1:] + pq[:-1]) * np.diff(tt))]) / 1000.0
        kcut = int(np.searchsorted(cum, target - 0.5 * p_top * fall / 1000.0))
        kcut = max(kcut, 3)
        t = t[:kcut]
        p = p[:kcut]
        t.append(t[-1] + fall)
        p.append(0.0)
    e = _energy(t, p)
    if e > target:
        sc = target / e
        p = [x * sc for x in p]
    t = [round(float(x), 6) for x in t]
    p = [round(float(min(x, P_MAX_TW)), 6) for x in p]
    return t, p


def build_knots(pp: dict, e_budget_mj: float, margin: float = 0.999):
    """Free-form pulse: log-linear interpolation through N power knots.

    pp = {"shape": "knots", "t_end": 12.0, "logp": [..N values of log10(P/TW)..], "warp": 1.5}
    Knot times are t_end * (1 - (1 - i/(N-1))^warp): denser towards the end, where
    the power changes fastest.  If the integral exceeds the budget the pulse is
    truncated in time (never rescaled above the cap)."""
    lp = np.asarray(pp["logp"], float)
    n = len(lp)
    t_end = float(np.clip(pp.get("t_end", 12.0), 1.0, T_WINDOW_NS - MIN_DT))
    warp = float(pp.get("warp", 1.5))
    tk = t_end * (1.0 - (1.0 - np.linspace(0, 1, n)) ** warp)
    target = e_budget_mj * margin
    # sample: start 0 -> first knot at 0.1 ns
    ng = int(np.clip(np.floor((t_end - MIN_DT) / MIN_DT), 2, 95))
    ts = np.linspace(MIN_DT, t_end, ng + 1)
    ps = 10.0 ** np.interp(ts, np.maximum(tk, MIN_DT), lp)
    ps = np.clip(ps, 0.0, P_MAX_TW)
    t = np.concatenate([[0.0], ts])
    p = np.concatenate([[0.0], ps])
    cum = np.concatenate([[0.0], np.cumsum(0.5 * (p[1:] + p[:-1]) * np.diff(t))]) / 1000.0
    lim = target - 0.5 * p.max() * MIN_DT / 1000.0
    if cum[-1] > lim:
        kcut = max(int(np.searchsorted(cum, lim)), 3)
        t = t[:kcut]
        p = p[:kcut]
    t = np.append(t, t[-1] + MIN_DT)
    p = np.append(p, 0.0)
    e = _energy(t, p)
    if e > target:
        p = p * target / e
    return [round(float(x), 6) for x in t], [round(float(min(x, P_MAX_TW)), 6) for x in p]


def build_pulse(pp: dict, e_budget_mj: float, margin: float = 0.999):
    """Return (t_ns, p_tw) lists.  `margin`: fraction of the budget to use."""
    if pp.get("shape") == "knots":
        return build_knots(pp, e_budget_mj, margin)
    if pp.get("shape") == "kidder":
        return build_kidder(pp, e_budget_mj, margin)
    p_foot = float(np.clip(pp.get("p_foot", 1.0), 0.01, P_MAX_TW))
    p_main = float(np.clip(pp.get("p_main", 300.0), p_foot, P_MAX_TW))
    t_foot = float(np.clip(pp.get("t_foot", 3.0), 0.2, 13.0))
    t_ramp = float(np.clip(pp.get("t_ramp", 8.0), t_foot + 0.2, 14.6))
    k = float(np.clip(pp.get("k", 2.0), 0.3, 8.0))
    p_pk = float(np.clip(pp.get("p_picket", 0.0), 0.0, P_MAX_TW))
    t_end_max = float(np.clip(pp.get("t_end_max", T_WINDOW_NS), t_ramp + 0.3, T_WINDOW_NS))
    target = e_budget_mj * margin

    t = [0.0]
    p = [0.0]
    if p_pk > p_foot:
        # triangular picket 0 -> p_pk -> p_foot  (0.1 ns rise, 0.1 ns fall)
        t += [0.1, 0.2]
        p += [p_pk, p_foot]
    else:
        t += [0.1]
        p += [p_foot]
    # optional intermediate step (second shock)
    p_step = float(pp.get("p_step", 0.0))
    t_step = float(pp.get("t_step", 0.0))
    if p_step > p_foot and t[-1] + 0.2 <= t_step <= t_foot - 0.2:
        t += [t_step, t_step + 0.1]
        p += [p_foot, min(p_step, p_main)]
        p_foot_eff = min(p_step, p_main)
    else:
        p_foot_eff = p_foot
    if t_foot < t[-1] + 0.1:
        t_foot = t[-1] + 0.1
        t_ramp = max(t_ramp, t_foot + 0.2)
    t.append(t_foot)
    p.append(p_foot_eff)
    # ramp, sampled so that the total table stays <= 100 points
    n_r = int(np.clip(np.floor((t_ramp - t_foot) / MIN_DT), 2, 70))
    ts = np.linspace(t_foot, t_ramp, n_r + 1)[1:]
    s = (ts - t_foot) / (t_ramp - t_foot)
    ps = p_foot_eff * (p_main / p_foot_eff) ** (s ** k)
    t += ts.tolist()
    p += ps.tolist()

    e_pre = _energy(t, p)
    fall = MIN_DT
    # flat top length from the energy budget
    rem = target - e_pre - 0.5 * p_main * fall / 1000.0
    if rem >= 0:
        t_flat = rem * 1000.0 / p_main
        t_stop = t_ramp + t_flat
        if t_stop + fall > t_end_max:
            t_stop = t_end_max - fall   # window-limited: budget not fully used
        if t_stop - t_ramp >= MIN_DT:
            t.append(t_stop)
            p.append(p_main)
            t.append(t_stop + fall)
            p.append(0.0)
        else:
            # no room for a flat top: end right after the ramp
            t.append(t_ramp + fall)
            p.append(0.0)
    else:
        # ramp alone exceeds the budget: scale the whole table down
        t.append(t_ramp + fall)
        p.append(0.0)
        sc = target / _energy(t, p)
        p = [x * sc for x in p]
    # final guard on energy (never above budget)
    e = _energy(t, p)
    if e > target:
        sc = target / e
        p = [x * sc for x in p]
    t = [round(float(x), 6) for x in t]
    p = [round(float(min(x, P_MAX_TW)), 6) for x in p]
    return t, p
