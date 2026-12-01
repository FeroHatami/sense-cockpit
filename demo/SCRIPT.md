# Sense Cockpit · Team Sense: talk track

**Slot: 3 min pitch + 1 min Q&A.** 8 slides, about 370 spoken words: ~160 s at 140 wpm, ~175 s with numbers read slowly.
Keys: arrows or space to move, `f` fullscreen, `t` elapsed time (the clock starts on the first key press).
**Live physics:** on slide 3 press `i` to open the Implosion Lab (`demo/implosion.html`, offline, real MULTI data): space plays the implosion, 1/2/3 switches 351/527/1053 nm, drag on the r–t diagram to scrub. Use it in Q&A or if the pitch runs short; it costs ~20 s.
Submission PDF: `demo/SenseCockpit_TeamSense.pdf` (re-export command at the bottom).
This file and `demo/demo.html` are owned by the pitch session; earlier versions: `*_v1.*`, `*_fusionfinish_1535.*`.

## 1. Sense Cockpit (10 s)
We are Team Sense. This is Sense Cockpit: a physicist states a hypothesis in plain language, agents turn it into runs of the unmodified MULTI-IFE code, and come back with a verdict.

## 2. Problem (25 s)
The task: compress a frozen DT sphere as hard as possible, measured as volume-averaged rho R, at three wavelengths with 1, 1.5 and 2 megajoules, 330 terawatts and a 15-nanosecond window. A flat full-power pulse gives 0.17. Random search over 2,400 designs stops at 0.50. We reach 1.23.

## 3. The physics (30 s)
Here is how. Every line is one shell of the target in a real MULTI run; green is fuel. A weak foot sends a first shock through cold fuel, you see the kinks. Then the power rises only as the shell converges, so later shocks catch up near the centre instead of heating the fuel early. Stagnation at 16 nanoseconds, just after the pulse must end: rho R 1.23, mean density 198 grams per cubic centimetre.

## 4. Results (20 s)
Verified at scoring resolution: 1.23 at 351 nanometres, 1.04 at 527, 0.76 at 1053. Every rule check passes, and the designs are robust: a 2 percent error in any parameter costs at most 2.4 percent.

## 5. The cockpit (25 s)
This is the tool. On top, how we got here: every idea that worked, from 0.17 to 1.23. Below, the champion per wavelength with its layer stack and rule checks. Further down, the implosion plays back, the physicist types a hypothesis, and every dot is one MULTI run you can click.

## 6. Tech stack and architecture (30 s)
Claude is the planner, but it can only write a plan in a fixed JSON schema, and a guard checks every design against the organisers' rules before MULTI starts. 15,500 runs so far. On top runs the Autopilot: memory of all runs, a Gaussian-process surrogate, and Claude as critic. After CMA-ES had converged at 1.16, it reached 1.23 in 12 rounds.

## 7. Which wavelength is most efficient? (20 s)
351 nanometres, at every energy. At 1 megajoule: 1.21 against 0.82 and 0.52. Infrared is absorbed at nine times lower density, far from the ablation front, so 2 megajoules at 1053 reach 37 percent less than 1 megajoule of UV.

## 8. Next steps (15 s)
Next: free-form pulses, graded ablators, tungsten instead of gold; fan the runs out on a cluster with the surrogate choosing what to run; and let the Autopilot pick the layer stack itself. Thank you.

---

## Q&A crib (1 min, one sentence each)
- **Gold allowed?** Au tables ship with MULTI (CPC88) and the brief allows materials with MULTI tables; if not, tungsten is a drop-in, and our best no-gold design (Be) reaches 0.70 at 351 nm.
- **Resolution?** Scoring zoning (400 DT cells, ablator ≤ 0.15 µm) to 100 ns. Finer zoning (800 DT, 0.075 µm) gives 1.247 / 1.054 / 0.731, so 351 and 527 are converged within ~2 %, 1053 within ~4 %.
- **Why does 527 not beat 351 with 50 % more energy?** Power and the 15 ns window are capped, so the extra energy cannot become pressure; ablation pressure falls roughly as (I/λ)^(2/3).
- **Fair comparison?** Pulses rescaled on each champion target, not re-optimised per energy (stated on the chart).
- **1053 design?** A gold coat raises absorption from ~30 % to 55 %; a 0.6 µm Al overcoat removes MULTI NaN crashes on bare gold.
- **Peak power?** Delivered peak 329.6 TW (0.1 ns average) against the 330 TW limit; pulse tables peak at 327 / 327 / 321 TW.
- **LPI?** Peak intensity ~7×10¹⁵ W/cm² at 351 nm; laser-plasma instabilities are not modelled in MULTI.

## Numbers and where they come from
| slide | number | source |
|---|---|---|
| 2, 4 | 1.23 / 1.04 / 0.76, energies, targets | `submission/design_*nm.json` (`cockpit/report.py`) |
| 2 | 0.17, 0.50, 2,400 designs | `HANDOFF.md` key findings 1–2 |
| 3 | figure, 16.0 ns, ⟨ρ⟩ 198 | `runs/physics_351_champion.json` → `demo/make_physics_fig.py` |
| 4 | 24/24, −2.4 % | `runs/logs/robust_351.log`, `runs/robustness.json` |
| 6 | 15,500 runs; 1.16 → 1.23 in 12 rounds (2 + 10) | cockpit header; `runs/logbook.jsonl` autopilot entries |
| lab | all three champions, trajectories, ρR(t) | `runs/physics_champions.json` → `demo/build_implosion.py` |
| 7 | 1.21 / 0.82 / 0.52 at 1 MJ; −37 % | `runs/efficiency_study_v2.json` (current champions, near-scoring zoning) |

Re-export the PDF after editing the deck (from the project root):
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer --virtual-time-budget=3000 --print-to-pdf="$PWD/demo/SenseCockpit_TeamSense.pdf" "file://$PWD/demo/demo.html"`
