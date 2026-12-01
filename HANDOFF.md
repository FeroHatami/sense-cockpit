# HANDOFF — Marvel Fusion hackathon (AI x Science, 1 Dec 2026)

Owner wants this finished end to end, autonomously, fast, with no questions. Written 13:25 CET.

## The task (from `DocPipline/PDF/*.pdf`)
Maximise ρ̄R = 3·M(R)/(4πR²) (R ≤ DT radius, M(R) ≥ 50 % of DT mass, max over R and time) of a **solid cryogenic DT sphere + ablator layers**, laser direct drive, with **unmodified MULTI-IFE m150304**. One design per wavelength:
351 nm / 1.0 MJ, 527 nm / 1.5 MJ, 1053 nm / 2.0 MJ; P ≤ 330 TW; pulse inside 0–15 ns; table starts/ends at 0, spacing ≥ 0.1 ns; no CH / HDC.
Fixed: igeo 3, flf 0.06, model 0, zmin 0.1, iradia 1, pulse_3d itype 4, 100 rays, bexp 8, fwhm 1.78·R0, rmax 3.55·R0, ileft 1, iright 0.
Scoring re-run: 400 uniform DT cells, ablator cells ≤ 0.15 µm, 100 ns.
Deliverables: 3 MULTI input files + short physically justified answer "which wavelength is most efficient, does more energy at longer wavelength pay off?".
Judging: (1) compression, (2) cockpit: interface + agent workflow a physicist would use, (3) next steps: scaling in parameters, compute, autonomy.

## What exists (all in this folder)
- `multi/` — unpacked code; `multi_ife` (standard gfortran build), `multi_ife_O2` (fast, bit-identical results), `tables/`.
- `.venv/` — Python 3.12 + numpy/scipy/matplotlib. Always run scripts as files from `cockpit/` (`cd cockpit && ../.venv/bin/python x.py`); **never pipe a multiprocessing script via stdin** (spawn bomb).
- `cockpit/engine.py` — design dict → fort.12, run, parse fort.10, score, rule checker. Zonings: `fast`, `mid`, `n200_d0.15` (near-scoring, ~12 s, within 1–2 % of scoring), `score`.
- `cockpit/pulse.py` — pulse families (`kidder` is the one used), `optimize.py` — parallel CMA-ES (`--fine` restricts layer thickness ranges, `--emax` caps energy fraction), `scan.py`, `batch.py`, `probe.py`.
- `cockpit/verify.py` — re-runs top candidates at scoring zoning/100 ns with the standard build, writes `runs/champions.json` and `submission/design_<wl>nm.input` (+ `.json`). `--key X` writes a champion under another key without touching the submission file.
- `cockpit/finalize.py` — `python finalize.py verify` verifies 527 + 1053 (Au+Al) and runs the efficiency study (each champion re-run at 0.5…budget MJ) → `runs/efficiency_study.json`. Without `verify` it only runs the study.
- `cockpit/agent.py`, `server.py`, `web/index.html` — the Fusion Cockpit (hypothesis → planner → guard → MULTI runs → verdict; explorer, inspector, logbook, submission panel). Start: `.venv/bin/python cockpit/server.py --port 8765` (launch config `fusion-cockpit` in `.claude/launch.json`). Tested in browser: champion cards, inspector plots, agent scan job all work.
- `runs/db.jsonl` (every run, ~9k), `runs/logbook.jsonl` (7 research-trail entries), `runs/champions.json`, `runs/logs/*.log`.

## Results so far (scoring zoning, 100 ns, standard build)
| λ | design | ρR g/cm² | E reported |
|---|---|---|---|
| 351 nm | R_DT 650 µm, Au 12.0 µm + Al 36.7 µm, Kidder pulse | **1.158** | 0.993 MJ |
| 351 nm alt (no gold) | R_DT ~590 µm, Be ~47 µm | 0.695 | 0.545 MJ |
| 527 nm | campaign `527_AuAl_fine1` running (best so far 0.87 at gen 4) | – | – |
| 1053 nm | queued by `cockpit/c4.sh` (starts when 527 ends) | – | – |

Check progress: `grep "gen " runs/logs/527_AuAl_fine1.log | tail -1` (720 evals ≈ 17 min; 1053: 480 evals). If neither `pgrep -f optimize.py` nor `pgrep -f c4.sh` shows anything and the 1053 log has no `BEST` line, relaunch:
`cd cockpit && ../.venv/bin/python optimize.py --wl 1053 --layers Au,Al --family kidder --tag 1053_AuAl_fine1 --evals 480 --zoning n200_d0.15 --texit 20 --lam 24 --seed 77 --sigma 0.18 --restarts 1 --fine --warm ../runs/best_527_AuAl_fine1.json` (the warm file = the `{"wavelength_nm"...` JSON line grepped from the 527 log; for 527 the warm file is `runs/best_351_AuAl.json`).

## Key physics findings (use in answer, README, deck)
1. Random search fails (best 0.50): everything is shock timing.
2. Flat high-power pulses → one strong shock, adiabat 15–60, ρR ≤ 0.17.
3. Kidder-type rise P = P_foot·(1−((t−t0)/(tc−t0))²)^−q with tc ≈ 14–15 ns keeps adiabat ≈ 1.1–2.7; the 15 ns window is the binding constraint, stagnation at 15–16.5 ns.
4. Fixed beam (fwhm 1.78·R0) overfills the shrinking target → Be designs absorb ~20 % in the main pulse and use only ~0.55 MJ.
5. Thin high-Z pusher (Au 8–16 µm) under Al ablator (20–40 µm): impedance mismatch splits the drive into weak shocks, absorbed energy doubles (≈0.5–0.6 MJ), ρR +65 % vs Be-only. Broad plateau (R 500–650 µm).
6. Coarse zoning misleads by 15–30 %; ablator cell size is what matters; 0.15 µm is within 2–5 % of 0.075 µm.
7. Radius scan at fixed pulse: optimum 600–650 µm; 1100 µm → 0.44 (late stagnation, adiabat 7).

## Open risk to state honestly to the owner
- **Gold**: Au tables come from MULTI's own distribution (`tables/CPC88`, CPC 1988). The brief allows "all materials for which MULTI tables exist" but its table list names DT, DT20keV, Carbon, Al, Be and W (Tungsten2015, not in our archive). Owner should confirm Au with the organisers; W would be a drop-in replacement. Be-only alternates are much weaker.
- Peak intensity of the champions is ~6×10¹⁵ W/cm² (LPI not modelled in MULTI).
- LLM planner in the cockpit is untested: no `ANTHROPIC_API_KEY`, and `claude -p` login is expired. Offline planner works. Backends: env `ANTHROPIC_API_KEY`, or `COCKPIT_USE_CLAUDE_CLI=1`.
- gfortran (Homebrew gcc) and the venv were installed for this.

## Remaining work, in order (be fast, no polishing loops)
1. Wait for 527 and 1053 campaigns → `cd cockpit && ../.venv/bin/python finalize.py verify` (verifies both, writes submission files, runs efficiency study). Check every champion's reported energy ≤ budget.
2. Write `submission/EFFICIENCY_ANSWER.md` (≤ 200 words) from `runs/efficiency_study.json` + champions: ρR, ρR per MJ, absorbed fraction per wavelength; equal-energy (1 MJ) comparison; physics: critical density ∝ 1/λ², ablation pressure ∝ (I/λ)^(2/3), absorption, whether extra energy compensates.
3. Add logbook entries for the wavelength findings (append to `runs/logbook.jsonl`, same schema).
4. `README.md` at root: what it is, how to run cockpit, results table, architecture (physicist → agents → MULTI → results), guard, next steps (parameters: free-form pulses/more layers/own W tables; compute: every run is an independent process → cluster/cloud fan-out, surrogate model on db.jsonl; autonomy: LLM planner + logbook loop, auto-promotion via verify.py).
5. Demo deck with the `hackathon-demo-deck` skill (already invoked once; owner's standing wish is full autonomy, so skip its approval step): `demo/demo.html` + `demo/SCRIPT.md`, ≤ 7 slides, screenshots of the cockpit in `demo/media/`, run the audit. Real numbers only.
6. Final check: restart cockpit, confirm three champion cards and the submission panel, then report to owner: results table, file locations, the gold question, what was not verified.

## STATUS 1 Dec 2026, after the finishing session: ALL DONE
Scoring zoning, standard build: 351 nm 1.158 (0.993 MJ), 527 nm 1.011 (1.369 MJ), 1053 nm 0.645 (1.947 MJ); all rule checks pass.
Written: `submission/design_{351,527,1053}nm.input`, `submission/EFFICIENCY_ANSWER.md`, `README.md`, `demo/demo.html` + `demo/SCRIPT.md` + `demo/media/` (audit clean at 3 sizes), 3 new logbook entries, `runs/efficiency_study.json`, `cockpit/report.py` (prints the results table).
Still open: gold-table question for the organisers; LLM planner: planning step tested OK with an API key (cockpit/llm_test.py), key is not stored anywhere, cockpit server still runs offline; efficiency study rescales pulses instead of re-optimising.

## STATUS 1 Dec 2026, final (supersedes the block above)
Scoring zoning, standard build, all rule checks pass: 351 nm 1.228 (0.995 MJ, Au 12.4 + Al 21.7, R 573), 527 nm 1.039 (1.497 MJ, Au 17.1 + Al 21.7, R 653), 1053 nm 0.763 (1.819 MJ, Au 11.8 + Al 25.5 + Au coat 7.3 + Al overcoat 0.6, R 562).
New: `cockpit/autopilot.py` (memory + GP surrogate + LLM critic; cockpit tab "Autopilot"), `cockpit/robust.py` -> `runs/robustness.json`, gold absorption coat for 1053 nm, Al overcoat against MULTI's bare-gold first-step NaN (`nanmap.py`, `nanmap2.py`), `pcheck.py` (delivered power).
Set aside in `runs/champions.json`: `527_fragile_3layer`, `1053_fragile_3layer` (NaN-prone, do not submit), `527_4layer_alt` (1.041 but not converged under finer zoning).
API key is in `.claude/launch.json` (do not share that file).
Open: gold question for organisers; peak power margin 0.1 % (329.6 of 330 TW delivered, 0.1 ns average); 1053 four-layer search stopped early, Autopilot not run on it; starting Autopilot from the cockpit button not tested (CLI path tested).
