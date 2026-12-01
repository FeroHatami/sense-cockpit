# Sense Cockpit

Marvel Fusion "AI x Science" hackathon, 1 December 2026.

An agent-driven design loop around the **unmodified MULTI-IFE (m150304)** code that maximises the volume-averaged areal density ρ̄R = 3·M(R)/(4πR²) of a laser-driven solid DT sphere, plus a browser cockpit in which a physicist states a hypothesis in plain language and gets MULTI runs and a verdict back.

## Results

All numbers are from the scoring re-run: 400 uniform DT cells, ablator cells ≤ 0.15 µm, 100 ns, standard gfortran build. Energy is the value MULTI itself reports.

| Wavelength | Budget | Target (from the centre outwards) | ρ̄R (g/cm²) | Laser energy used | Input file |
|---|---|---|---|---|---|
| 351 nm | 1.0 MJ | DT 573 µm, Au 12.4 µm, Al 21.7 µm | **1.228** | 0.995 MJ (50 % absorbed) | `submission/design_351nm.input` |
| 527 nm | 1.5 MJ | DT 653 µm, Au 17.1 µm, Al 21.7 µm | **1.039** | 1.497 MJ (49 % absorbed) | `submission/design_527nm.input` |
| 1053 nm | 2.0 MJ | DT 562 µm, Au 11.8 µm, Al 25.5 µm, Au coat 7.3 µm, Al overcoat 0.6 µm | **0.763** | 1.819 MJ (55 % absorbed) | `submission/design_1053nm.input` |

All pulses are Kidder-type rises with a picket; table peak power 327 / 327 / 321 TW.

Short answer on wavelength efficiency: [submission/EFFICIENCY_ANSWER.md](submission/EFFICIENCY_ANSWER.md).

Alternate without gold (351 nm, Be ablator only, R_DT ~590 µm): ρ̄R 0.695 g/cm² at 0.545 MJ, in `submission/alt_no_gold/`. There is no gold-free design for 527 or 1053 nm.

### Robustness of the three designs (`runs/robustness.json`, `cockpit/robust.py`)

| | 351 nm | 527 nm | 1053 nm |
|---|---|---|---|
| Worst single ±2 % parameter change | −2.4 % | −0.8 % | −1.7 % |
| All parameters jittered by 1 % (16 runs): mean / minimum | 1.205 / 1.183 | 1.017 / 1.009 | 0.763 / 0.752 |
| Finite runs out of 24 radius-jittered copies at scoring zoning | 24 | 24 | 24 |
| Finer zoning: 800 DT cells and 0.075 µm ablator cells | 1.247 | 1.054 | 0.731 |

(Sensitivity rows are at near-scoring zoning, 200 DT cells, where the unperturbed values are 1.214 / 1.024 / 0.764.) The 351 and 527 nm numbers rise slightly with finer zoning; the 1053 nm number falls by 4 %, so it is the least converged.

### Open question for the organisers: gold

All champions use gold. The gold tables are the ones shipped with MULTI (`multi/tables/CPC88`). The brief allows "all materials for which MULTI tables exist", but its own table list names DT, Carbon, Al, Be and W (Tungsten2015, which is not in our archive). If gold is not accepted, tungsten is a drop-in replacement once its tables are available; the beryllium-only alternate is much weaker.

## Pitch (Team Sense)

- Slides (submission PDF): [`demo/SenseCockpit_TeamSense.pdf`](demo/SenseCockpit_TeamSense.pdf) · live deck: [`demo/demo.html`](demo/demo.html) · talk track: [`demo/SCRIPT.md`](demo/SCRIPT.md)
- Implosion Lab, interactive and offline with real MULTI output of the three champions: [`demo/implosion.html`](demo/implosion.html) (built by `demo/build_implosion.py` from `runs/physics_champions.json`)

## Run it

```bash
.venv/bin/python cockpit/server.py --port 8765
```

MULTI-IFE itself is not included in this repository (it is distributed by its author, R. Ramis, and was provided by the organisers). Unpack the MULTI-IFE package into `multi/` and build it there: `gfortran m150304.f95 -o multi_ife` (standard build) and `gfortran -O2 m150304.f95 -o multi_ife_O2` (fast build); `MULTI_EXE` overrides the executable path. Set `ANTHROPIC_API_KEY` in the environment to enable the LLM planner and critic.

Then open http://localhost:8765. Requirements: gfortran-built `multi/multi_ife` (and the faster, bit-identical `multi_ife_O2`), Python 3.12 with numpy, scipy and matplotlib in `.venv/`.

Scripts are run as files from `cockpit/` (never piped through stdin, because they use multiprocessing):

```bash
cd cockpit && ../.venv/bin/python optimize.py --wl 351 --layers Au,Al --family kidder --tag my_run --evals 480 --zoning n200_d0.15 --fine
```

```bash
cd cockpit && ../.venv/bin/python verify.py --wl 351 --k 5 --mats "Au+Al"
```

## What the cockpit shows

- **How we got here:** the five ideas that took ρ̄R from 0.17 to 1.23 g/cm² at 351 nm, as a step chart with one plain sentence each.
- **Champion cards:** one per wavelength, with the target's layers as a cross-section bar and every rule check.
- **Watch the implosion:** an animated cross-section of the champion's actual scoring run (fuel, ablator layers, laser beams), with live time, laser power, compression and ρ̄R, a plain-language caption for each phase, and a magnifier at peak compression. Switch between 351, 527 and 1053 nm.
- **Three wavelengths, one answer:** ρ̄R against laser energy, absorbed fraction and ρ̄R per MJ side by side.
- **How robust is it:** clean-run count, worst case with all parameters 1 % off, change under a finer grid, and the loss for a 2 % error in each parameter.
- Below that: hypothesis box and logbook, run explorer, Autopilot, run inspector, guard and submission panel.

## Architecture

```
physicist ──hypothesis──▶ planner (LLM) ──plan, fixed JSON schema──▶ guard ──▶ MULTI-IFE runs (parallel) ──▶ verdict + logbook
                                                                       ▲
Autopilot:  memory (every run) ──▶ surrogate proposes ──────────────────┘──▶ critic (LLM) sets the next search radius
```

| Part | File | Job |
|---|---|---|
| Engine | `cockpit/engine.py` | design dict → `fort.12`, run MULTI, parse `fort.10`, compute ρ̄R, rule checker |
| Pulse families | `cockpit/pulse.py` | Kidder-type rise and others, always emitted as a legal power table |
| Optimiser | `cockpit/optimize.py` | parallel CMA-ES over radius, layer thicknesses and pulse parameters |
| Autopilot | `cockpit/autopilot.py` | memory + Gaussian-process surrogate + LLM critic, see below |
| Verification | `cockpit/verify.py` | re-runs the best candidates at scoring zoning with the standard build, writes `runs/champions.json` and `submission/` |
| Robustness | `cockpit/robust.py` | sensitivity, numerical stability and zoning convergence of the champions |
| Efficiency study | `cockpit/finalize.py` | each champion re-run at 0.5 MJ up to its budget |
| Agent | `cockpit/agent.py` | hypothesis → plan → guard → runs → verdict; LLM planner with offline fallback |
| Cockpit | `cockpit/server.py`, `cockpit/web/index.html` | champion cards, explorer, Autopilot tab, run inspector, logbook, guard, submission panel |

### Autopilot: memory + surrogate + critic

Three components in one closed loop (`cockpit/autopilot.py`, also a tab in the cockpit):

1. **Memory:** every scoring-fidelity MULTI run of the wavelength and layer stack, from all earlier campaigns (`runs/db.jsonl`).
2. **Surrogate:** a Gaussian-process model of ρ̄R around the best design, re-fitted every round. It proposes 24 designs; far from data it falls back to the mean, so it does not invent optimistic extrapolations. Its leave-one-out accuracy is reported every round.
3. **Critic:** an LLM reads each round's outcome (improvement, surrogate error, failed runs) and sets the next search radius and exploration weight, with a fixed rule as fallback.

The surrogate only chooses what to run; every reported number is a real MULTI-IFE result, and every proposal passes the guard. On 351 nm, 12 rounds (272 runs) took the champion from 1.158 to 1.228 g/cm² at scoring zoning, after CMA-ES had converged. A first quadratic surrogate overpredicted by 0.5–0.8 g/cm² and was replaced; that failure is why the model and its error are shown to the user.

### The guard

Agents can only emit plans in a fixed JSON schema. Every design is checked against the organisers' parameter list before MULTI starts: wavelength and energy budget, power ≤ 330 TW, pulse inside 0–15 ns starting and ending at 0 with table spacing ≥ 0.1 ns, no CH or HDC, and the fixed physics and ray-tracing settings (igeo 3, flf 0.06, model 0, zmin 0.1, iradia 1, 100 rays, fwhm 1.78·R0, rmax 3.55·R0). Violations are rejected and shown in the cockpit stream. Champions are only promoted by `verify.py`, which checks the energy MULTI reports, not the energy we asked for.

## What we learned (15,600 MULTI runs, all in `runs/db.jsonl`)

1. Random search fails (best 0.50 g/cm²): the problem is shock timing.
2. Flat high-power pulses launch one strong shock: adiabat 15–60, ρ̄R ≤ 0.17.
3. A Kidder-type rise P = P_foot·(1−((t−t0)/(tc−t0))²)^−q with tc ≈ 14–15 ns keeps the adiabat at about 2–2.7. The 15 ns window is the binding constraint; stagnation is at 15–18 ns.
4. The fixed beam (fwhm 1.78·R0) overfills the shrinking target, so beryllium-only designs absorb about 20 % in the main pulse and use only about 0.55 MJ.
5. A thin high-Z pusher (Au 8–17 µm) under an aluminium ablator (20–40 µm) splits the drive into weak shocks and doubles the absorbed energy: ρ̄R +65 % against beryllium only.
6. Coarse zoning misleads by 15–30 %. The ablator cell size is what matters.
7. At long wavelength the limit is absorption: 30 % on aluminium at 1053 nm. A gold coat on the outside raises it to 55 % and ρ̄R from 0.664 to 0.763 g/cm². At 351 nm the coat does not help.
8. MULTI returns NaN in the first time step when the laser meets bare solid gold, for about half of near-identical 1053 nm designs. A 0.3–2 µm aluminium overcoat removes this completely (96 of 96 runs finite). Without this check the coated design would have been a coin flip on the organisers' machine.
9. A 527 nm four-layer design scored 1.041 but fell to 0.93 with finer ablator cells; the two-layer design (1.039, stable under finer zoning) was submitted instead.
10. Even with more energy, longer wavelengths compress less: at equal energy (1.0 MJ) ρ̄R is 1.21 / 0.82 / 0.52 g/cm².

The full research trail, including refuted hypotheses, is in `runs/logbook.jsonl` and shown in the cockpit.

## Limits

- MULTI-IFE is 1D: no hydrodynamic instabilities. The champions reach about 5–7×10¹⁵ W/cm² peak intensity, where laser-plasma instabilities matter; MULTI does not model them.
- Peak power margin is small: the 351 and 527 nm tables peak at 327 TW, and MULTI's delivered power averaged over 0.1 ns is 329.6 TW, 0.1 % under the 330 TW limit. (A raw read-back between two output records a few ps apart shows 350–363 TW; that is differencing noise.)
- The 1053 nm result is the least converged in zoning (−4 % with finer cells), and the four-layer search was stopped early; the Autopilot was not run on it.
- The efficiency study rescales each champion's pulse to lower energy at near-scoring zoning; the 1.0 MJ re-optimisation was done for the two-layer 527 and 1053 nm targets only.
- The LLM planner, verdict and critic were each run end to end with an API key (one cockpit job, about 50 Autopilot rounds). Without a key the cockpit falls back to the offline planner. The key is stored in `.claude/launch.json`: do not share that file.

## Next steps

- **Parameters:** free-form pulse tables instead of one analytic family, more than two ablator layers and graded layers, tungsten with our own tables, a joint search over all three wavelengths.
- **Compute:** every MULTI run is an independent process of 10–60 s, so the search fans out linearly on a cluster or cloud batch. A surrogate model trained on `runs/db.jsonl` can screen candidates before MULTI is called.
- **Autonomy:** let the Autopilot choose the layer stack and pulse family itself, promote candidates automatically through `verify.py` and `robust.py`, and keep the guard as the fixed boundary that makes unattended runs safe.

## Files

- `submission/` — the three input files, their design JSON, the efficiency answer
- `runs/` — run database, champions, logbook, efficiency study, robustness study, campaign logs
- `demo/` — `demo.html` (deck), `SCRIPT.md` (talk track), `media/`
- `HANDOFF.md` — working notes
