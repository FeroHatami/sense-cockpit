"""Physics figure for the deck: r-t diagram of the 351 nm champion (real MULTI-IFE output, scoring zoning).
Data: runs/physics_351_champion.json (from the cockpit's /api/champion_detail?wl=351&zoning=score).
Run: .venv/bin/python demo/make_physics_fig.py  ->  demo/media/physics_351.png"""
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BOX = dict(boxstyle="round,pad=0.3", fc="#0b0d12", ec="none", alpha=0.85)
ROOT = Path(__file__).resolve().parents[1]
D = json.loads((ROOT / "runs/physics_351_champion.json").read_text())
P, R = D["result"]["profiles"], D["result"]
BG, FG, MUT, LINE, ACC, WARM = "#0b0d12", "#f4f6fa", "#9aa3b2", "#262c38", "#5eead4", "#fbbf24"
plt.rcParams.update({"font.size": 22, "text.color": FG, "axes.labelcolor": MUT, "xtick.color": MUT, "ytick.color": MUT,
                     "axes.edgecolor": LINE, "font.family": "sans-serif"})

fig = plt.figure(figsize=(16.8, 7.4), dpi=120, facecolor=BG)
gs = fig.add_gridspec(2, 2, width_ratios=[1.75, 1], hspace=0.6, wspace=0.3, left=0.06, right=0.985, top=0.93, bottom=0.12)
ax = fig.add_subplot(gs[:, 0]); ax2 = fig.add_subplot(gs[0, 1]); ax3 = fig.add_subplot(gs[1, 1])
for a in (ax, ax2, ax3):
    a.set_facecolor(BG); a.grid(color=LINE, lw=1); [s.set_visible(False) for s in ("top", "right") for _ in [0] if a.spines[s].set_visible(False)]

t = np.array(P["t_ns"]); T = np.array(P["traj_um"]); dt = P["traj_is_dt"]
for k in range(T.shape[0]):
    ax.plot(t, T[k], color=ACC if dt[k] else MUT, lw=1.6 if dt[k] else 1.2, alpha=0.9 if dt[k] else 0.55)
ax.set_xlim(0, 19); ax.set_ylim(0, 680)
ax.set_xlabel("time (ns)"); ax.set_ylabel("radius (µm)")
# laser pulse on a twin axis
tw = ax.twinx(); pt, pp = np.array(D["pulse"]["t_ns"]), np.array(D["pulse"]["p_tw"])
tw.fill_between(pt, pp, color=WARM, alpha=0.18, lw=0); tw.plot(pt, pp, color=WARM, lw=2.5)
tw.set_ylim(0, 640); tw.set_yticks([0, 330]); tw.set_yticklabels(["0", "330 TW"]); tw.tick_params(colors=WARM, labelsize=18)
for s in tw.spines.values(): s.set_visible(False)
ax.axvline(15, color=MUT, ls="--", lw=1.5); ax.text(14.85, 655, "pulse must end\nat 15 ns", ha="right", va="top", fontsize=18, color=MUT)
tp = R["t_peak_ns"]
ax.annotate(f"stagnation {tp:.1f} ns\nρR = {R['rhoR']:.2f} g/cm²", xy=(tp, R["R_peak_um"]), xytext=(15.3, 420), bbox=BOX,
            fontsize=20, color=ACC, fontweight="bold", arrowprops=dict(arrowstyle="->", color=ACC, lw=2))
ax.text(4.2, 330, "first shock crosses the\ncold fuel (kinks in the lines)", fontsize=18, color=FG, bbox=BOX)
ax.text(0.6, 120, "power rises only as the shell converges:\nlater shocks catch up near the centre", fontsize=18, color=WARM, bbox=BOX)
ax.text(0.3, 690, "DT fuel", color=ACC, fontsize=18, fontweight="bold")
ax.text(3.0, 690, "ablator (Au + Al)", color=MUT, fontsize=18, fontweight="bold")
ax.text(9.0, 690, "laser pulse", color=WARM, fontsize=18, fontweight="bold")

# rho R (t)
ax2.plot(t, P["rhoR"], color=ACC, lw=3); ax2.set_xlim(10, 19); ax2.set_ylim(0, 1.4)
ax2.set_title("volume-averaged ρR (g/cm²)", fontsize=20, color=FG, loc="left"); ax2.set_xlabel("time (ns)")
# density profile at peak
pk = P["peak"]; x = np.array(pk["xc_um"]); rho = np.array(pk["rho"]); isdt = np.array(pk["is_dt"])
ax3.plot(x[isdt], rho[isdt], color=ACC, lw=3); ax3.plot(x[~isdt], rho[~isdt], color=MUT, lw=2)
ax3.set_xlim(0, 120); ax3.set_ylim(0, 340); ax3.set_xlabel("radius (µm)")
ax3.set_title(f"density at peak (g/cm³) · ⟨ρ⟩ = {R['rho_mean_peak']:.0f}", fontsize=20, color=FG, loc="left")
out = ROOT / "demo/media/physics_351.png"; fig.savefig(out, facecolor=BG); print(out)
