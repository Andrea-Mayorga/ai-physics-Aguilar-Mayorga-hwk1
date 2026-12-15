# Claim trace

Every quantitative claim in `README.md`, the lab notebook and the paper (`paper/paper_final_aguilar_mayorga.pdf`) → the output that produces it. All outputs come from `make reproduce` (module `atmflux.reproduce`) unless stated otherwise. JSON paths refer to `results/R_values.json`; `S` stands for `samples.<sample>`.

| # | Claim (README) | Value | Output file → key | Produced by | Checked by test |
|---|---|---|---|---|---|
| 1 | R_C, sub-GeV, σ weighting | 0.595 | `S."sub-GeV".sigma.R` | `reproduce.double_ratio_detail` | `test_documented_values` |
| 2 | Its error, uncorrelated / fully correlated | 0.069 / 0.141 | `…sigma.error_none.R`, `…sigma.error_full.R` | same | `test_documented_values` |
| 3 | Exclusion of R = 1, sub-GeV | 5.9σ / 2.9σ | `…sigma.error_none.exclusion_of_R1_sigma`, `…error_full…` | same | — (derived from 1–2) |
| 4 | R_C, multi-GeV, σ weighting | 0.701 | `S."multi-GeV".sigma.R` | same | `test_documented_values` |
| 5 | Its error, uncorrelated / fully correlated | 0.077 / 0.172 | `…sigma.error_none.R`, `…sigma.error_full.R` | same | `test_documented_values` |
| 6 | Exclusion of R = 1, multi-GeV | 3.9σ / 1.7σ | `…sigma.error_*.exclusion_of_R1_sigma` | same | — |
| 7 | Flux weighting: R_sub, R_multi | 0.572, 0.695 | `S."sub-GeV".flux.R`, `S."multi-GeV".flux.R` | same | `test_definition_changes_are_small` (difference < error) |
| 8 | Pull vs Super-K 2005 (sub, multi), errors none / full | 0.80 / 0.43; 0.01 / 0.00 | `S.<sample>.pull_vs_published_sigma_weighting."Super-K 2005"` | `reproduce.compare_with_published` | `test_precondition_c_agrees_with_published` (≤ 1σ) |
| 9 | Pull vs Kamiokande 1994 (sub, multi) | 0.05 / 0.03; 1.00 / 0.65 | `…"Kamiokande 1994"` | same | — |
| 10 | ν_e measured / predicted in every bin | 0.87–1.05 | `nue_sanity_ratio_per_bin`; also `results/run_log.jsonl`, step `nue_sanity` | `reproduce.check_nue_sanity` (stops the run outside 0.8–1.2) | `test_nue_agrees_without_oscillation` (within 15 %) |
| 11 | Sub-GeV range actually used: ν_e 0.158–1.33 GeV, ν_μ 0.251–1.33 GeV | — | `S."sub-GeV".<weighting>.range_used_gev` | `reproduce.used_range` | — |
| 12 | 12 ν_μ bins, 11 ν_e bins, 20 Honda zenith blocks | — | `run_log.jsonl`, step `load_inputs` | `reproduce.load_inputs` | `test_input_tables` |
| 13 | Input files match their published hashes | SHA-256 in `data/provenance.json` | `inputs_sha256`; `run_log.jsonl`, step `verify_inputs` | `reproduce.verify_inputs` | `test_corrupted_input_is_rejected` |
| 14 | Output is deterministic | SHA-256 of `R_values.json` in README | `results/R_values.json` | `reproduce.run` | `test_output_is_deterministic` |
| 15 | Figure C vs P | — | `results/R_comparison.pdf` | `proposal_figure.main(bracket=True)` | — (visual) |
| 16 | Two external sources, three datasets, downloaded again on 2026-11-25 and byte-identical to the 2026-10-13 copies | status `downloaded`, same SHA-256 | `provenance_aguilar_mayorga.json` → `datasets[].access.status`, `datasets[].sha256` | `data_pipeline_aguilar_mayorga.run(refresh=True)` (`make pipeline-refresh`) | `test_corrupt_download_is_rejected_and_cache_kept` (a different hash is rejected) |
| 17 | SQLite cache: 12 + 11 Super-K bins, 8080 Honda rows (20 blocks × 101 energies × 4 flavours), 0 missing fields | — | `provenance_aguilar_mayorga.json` → `rows_in_cache`, `rows_with_missing_fields`; `data/cache/atmflux_cache.sqlite` | `data_pipeline_aguilar_mayorga.write_cache` | `test_cache_matches_the_readers_used_by_layer_c` |
| 18 | 3 retries with exponential backoff; missing field → NaN sentinel, never 0 | — | `provenance_aguilar_mayorga.json` → `retry_policy`, `missing_field_sentinel` | `data_pipeline_aguilar_mayorga.fetch`, `_number` | `test_gives_up_after_three_retries`, `test_missing_field_becomes_logged_sentinel` |
| 19 | R_C for the 5 A₀ requests (incl. 0.1–30 GeV, σ: 0.631) | — | `results/a0_baseline.json` → `requests[].R_C`; also `python -m atmflux.baseline_a0 --dry-run` | `baseline_a0.reference_values` | — (same functions as claim 1) |
| 20 | A₀: 0/15 within 2 %; all 15 `estimated`; 13 answers in 0.87–1.00 (8 say oscillation-corrected, 4 data ≈ HKKM, 1 nothing), the 2 that assume oscillated spectra give 0.69 and 0.72; R_err covers the difference in only 1/15; 8,619 + 67,036 tokens; SDK 1.6.0 | — | `results/a0_baseline.json` → `requests[].runs[].R_A0`, `rel_diff`, `final_json.source_of_numbers`, `final_json.assumptions`, `final_json.R_err`, `usage`; `anthropic_sdk` | `baseline_a0.main` (`make baseline`); table in notebook section 4 | `test_parse_final_json_takes_the_last_block` (parsing only; model output is not testable) |
| 21 | Part 1: 45/45 within 2 % (Wilson 0.92–1.00, max 0.03 %); ablation 15/15 (max 1.72 %); A₀ 0/15, R = 1 0/15 | — | `results/agent_analysis.json` → success rates and per-request deviations; `results/agent_runs.json`, `results/agent_ablation.json` | `analyze_agent.main` (`make analysis`) | `test_agent_runs.py` (client plumbing and scoring; model output is not testable) |
| 22 | Part 2: memory R per config; counterfactual tracking (±0.1 around 0.6); flags; oscillations applied (hand-coded); weighting choices; topic shares; 71/72 parsed; cost | — | `results/open_analysis.json` → `summary.<config>/<sample>` (`R_memory`, `cf_runs_tracking`, `flags_anomaly_*`, `oscillation_applied`, `weightings`, `topics`, `cost_usd`), per run in `runs[]`; `results/open_decisions.md` | `analyze_open.main` (`make open-analysis`); `OSCILLATION_APPLIED` is hand-coded | `test_open_task.py` (counterfactual and prompts; model output is not testable) |
| 23 | Paper: data/prediction, sub-GeV, σ weighting: ν_μ 0.61, ν_e 1.03 | 0.61 / 1.03 | `S."sub-GeV".sigma.integrals` → `numu_data / numu_pred`, `nue_data / nue_pred` | `reproduce.double_ratio_detail` | — (derived from the integrals) |
| 24 | Paper: Wilson 95 % intervals: 45/45 → [0.92, 1]; 15/15 → [0.80, 1]; 0/15 → [0, 0.20]; 18/18 → [0.82, 1]; 9/18 → [0.29, 0.71]; 1/36 → [0.005, 0.14]; 3/12 → [0.09, 0.53]; 0/36 → [0, 0.10] | — | `results/agent_analysis.json` → `wilson95`; part-2 intervals from the counts in rows 25–28 with `analyze_agent.wilson` | `analyze_agent.wilson` | — |
| 25 | Paper: Sonnet + Opus low + Opus medium follow the hidden ×0.6 in 18/18 counterfactual runs; Haiku 5.5 low 5/6, high 3/6; Haiku 4.5 2/6 | — | `results/open_analysis.json` → `summary.<config>/<sample>.cf_runs_tracking` (summed over sub and multi) | `analyze_open.main` | `test_open_task.py` (the counterfactual itself) |
| 26 | Paper: counterfactual R, sub-GeV: Sonnet 0.338, Opus 0.349; real: 0.563, 0.581; Haiku 4.5 real R from 0.33 to 1.19 | — | `summary.<config>/<sample>.R_counterfactual`, `.R_real` | same | — |
| 27 | Paper: 71/72 answers complete (one Haiku 5.5 high hit `max_tokens`); R consistent with the run's own intermediates in 70/71 | — | `runs[].parsed`, `runs[].arithmetic_ok` | same | — |
| 28 | Paper: flags R as off: Sonnet, Opus low, Opus medium 3/6 each on counterfactual (9/18); 1/36 on real data over all settings | — | `summary.<config>/<sample>.flags_anomaly_counterfactual`, `.flags_anomaly_real` | same | — |
| 29 | Paper: oscillation applied to the prediction in 3/12 Haiku 5.5 counterfactual runs (0.34→0.56, 0.36→0.46, multi-GeV 0.55) and 0/36 real-data runs | — | `summary.<config>/<sample>.oscillation_applied`, `.R_cf_oscillation_applied`; the run list `OSCILLATION_APPLIED` (hand-coded) in `src/atmflux/analyze_open.py` | same | — (hand coding) |
| 30 | Paper: sub-GeV real data, Opus weights by σ in 6/6 runs (R = 0.581), Sonnet counts neutrinos (0.563); both use 1.0 GeV as upper limit | — | `runs[].weightings`, `runs[].ranges_requested`, `runs[].R` (condition `real`, sample `sub`) | same | — |
| 31 | Paper: oscillations raised as a decision in 0 % (Haiku 4.5), 50 % / 67 % (Haiku 5.5 low / high), 75 % (Sonnet), 58 % / 92 % (Opus low / medium) of 12 runs; visible vs neutrino energy only Opus, 25 % | — | `summary.<config>/<sample>.topics."oscillations"`, `."visible vs true energy"` (summed over sub and multi, ÷ 12) | same; topics by fixed regular expressions | — |
| 32 | Paper: quotes from model answers (Haiku 5.5 low sub cf run 2; Haiku 5.5 high sub cf run 0; Opus 5.5 medium sub cf run 1) | — | `results/open_runs.json` → `runs[19]`, `runs[29]`, `runs[64]` → `final_text`, `final_json.decisions`, `final_json.caveats` | `open_task.main` (stored model output) | — (read by the author) |
| 33 | Paper: part-2 cost about 6.3 USD (72 runs 5.10 + memory 0.23 + pilot 0.94); part-1 tokens 308,477 input + 148,708 output | — | `cost_usd` of every entry in `results/open_runs.json`, `open_memory.json`, `open_pilot.json` (summed); `results/agent_analysis.json` → `tokens` | `analyze_open.main`, `analyze_agent.main` | — |

**Published values (layer P)** quoted in the README and used for the pulls are hard-coded in `src/atmflux/proposal_figure.py` (`PUBLISHED`), transcribed from PDG 2026, ID S067DU0. They are inputs to the C-vs-P check only and are never available to the AI agent.

## Corrections to earlier documents

- The proposal v4 (written and slides) states that the flux-weighted R "differs by < 0.3σ" from the primary one. Measured: sub-GeV |ΔR| = 0.023, which is **0.34σ** in units of the primary (σ-weighted) uncorrelated error and 0.29σ in units of the flux-weighted error; multi-GeV |ΔR| = 0.006 (0.07σ). The README therefore makes no "< 0.3σ" claim.

## Claims from earlier documents not yet traced to an output

These appear in the proposal or in my notes but are **not** produced by `make reproduce`; they are not repeated in the README until a script produces them:

- Range of R_sub (0.565–0.610) and R_multi (0.689–0.704) when varying weightings and cuts.
- Effect of forgetting ν̄ on R_sub (0.630 both flavours; 1.180 only μ; 0.318 only e), intended to classify agent errors.
