"""pcheck.py - is the >330 TW 'reported peak power' real? Compare MULTI's cumulative laser energy with the pulse table."""
import json
from pathlib import Path
import numpy as np
import engine

if __name__ == "__main__":
    ch = json.loads((engine.ROOT / "runs/champions.json").read_text())
    for wl in ("351", "527", "1053"):
        out = engine.read_fort10(engine.ROOT / f"runs/champion_{wl}/fort.10")
        t = np.asarray(out["dyn"]["TIME"] if "TIME" in out["dyn"] else out["time"]) * 1e9
        e = np.asarray(out["dyn"]["LASER"]) * 1e-13            # MJ cumulative
        tt, pp = engine.resolve_pulse(ch[wl]["design"])
        tt, pp = np.asarray(tt), np.asarray(pp)
        etab = np.concatenate([[0], np.cumsum(0.5 * (pp[1:] + pp[:-1]) * np.diff(tt))]) * 1e-3   # TW*ns = kJ -> MJ
        e_tab_at = np.interp(t, tt, etab)
        m = t <= tt[-1] + 0.5
        dt, de = np.diff(t[m]), np.diff(e[m])
        ok = dt > 0
        praw = de[ok] / dt[ok] * 1e3
        i = int(np.argmax(praw))
        tmid = 0.5 * (t[m][1:] + t[m][:-1])[ok]
        print(f"{wl} nm: records {m.sum()}, min dt {dt[ok].min():.4f} ns, raw max dE/dt {praw.max():.1f} TW at t={tmid[i]:.3f} ns "
              f"(interval {dt[ok][i]*1e3:.2f} ps, table power there {np.interp(tmid[i], tt, pp):.1f} TW)")
        print(f"   max |E_MULTI - E_table| during the pulse: {np.abs(e[m] - e_tab_at[m]).max()*1e3:.2f} kJ ; "
              f"final E_MULTI {e[-1]:.5f} MJ, table integral {etab[-1]:.5f} MJ, table max {pp.max():.1f} TW")
        # power averaged over >= 0.1 ns windows
        g = np.arange(0, tt[-1] + 0.1, 0.1)
        eg = np.interp(g, t, e)
        print(f"   max power averaged over 0.1 ns windows: {(np.diff(eg) / 0.1 * 1e3).max():.1f} TW")
