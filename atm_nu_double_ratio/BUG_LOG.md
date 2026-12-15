# Bug log

Bugs and failures that actually occurred in this project (October–December 2026), in my code and in the behaviour of the AI tools, whether those tools were under study or helping me develop. Each entry gives the failure-mode category from the course taxonomy (*silent failure, hallucination, context overflow, loop, non-reproducibility*), the code affected (line numbers as of the `v1.0-final` tag), the fix and the test that now guards it. Entries marked **(evidence: notes only)** are documented in my working notes but left no trace in the code history.

Where a failure is a **result of the study** (a model under evaluation behaving badly), the fix is that it is measured and reported, not hidden.

---

## 1. Truncated Honda flux download — *silent failure*
**When:** October 2026, during the first data download (evidence: notes only).
**What:** the ICRR server once returned an incomplete `honda2014_kamioka_cosz20_solmin.d.gz`. A truncated table still parses: it just has fewer rows, so R would have come out slightly wrong without any error.
**Code:** `src/atmflux/reproduce.py:69` (`verify_inputs`), `:82` (full `gzip` read); `src/atmflux/data_pipeline_aguilar_mayorga.py:170` (`check_integrity`).
**Fix:** every input is checked against its registered SHA-256 and the `.gz` is fully decompressed before use. A mismatch stops the run and names the URL, and the raw cache is never overwritten with unverified bytes.
**Test:** `test_corrupted_input_is_rejected`, `test_corrupt_download_is_rejected_and_cache_kept`. *Gap:* both tests corrupt a file and catch it by its hash; no test feeds a truncated `.gz` that would only fail at decompression.

## 2. HEPData returned HTTP 403 and the pipeline quietly used the cache — *silent failure*
**When:** 2026-11-25/26.
**What:** HEPData's Cloudflare front end answers HTTP 403 to Python's `urllib`. The pipeline logged a warning, fell back to the valid raw cache, and the run looked successful, so "re-downloaded and verified" was not actually true. I found it by reading the log and probing with `curl`, which got 200 where `urllib` got 403.
**Code:** `src/atmflux/data_pipeline_aguilar_mayorga.py:123` (`_curl_open`), the default opener and the cache-fallback warning.
**Fix:** the system `curl` is used as transport, with its own user agent and no spoofing; `tenacity` handles retries. The provenance record now states for each file whether it was `downloaded` or taken from the cache. After the fix, all three inputs were downloaded again and were byte-identical to the registered copies.
**Test:** `test_failed_download_falls_back_to_valid_cache`, `test_failed_download_without_cache_stops_with_url`, `test_transient_errors_are_retried`, `test_not_found_is_not_retried`. These use no network, so none of them reproduces the real 403.

## 3. AI assistant: "forgetting ν̄ changes R by a factor ~2" — *hallucination*
**When:** before 2026-11-25, during planning in claude.ai (evidence: notes only).
**What:** the assistant stated that omitting antineutrinos would change R by about a factor of 2. I recomputed it with layer C: omitting ν̄ in both flavours gives R_sub = 0.630 (+6 %), only in μ 1.180, only in e 0.318.
**Code:** none (planning notes).
**Fix:** the notes were corrected with the computed values, which were then used as signatures when classifying failures in part 1.
**Test:** none; the guard is the ν_e sanity check (`reproduce.py`, `check_nue_sanity`: measured/predicted ν_e must be within 0.8–1.2 per bin), which catches a missing ν̄ in the electron flavour.

## 4. A₀ ran in the wrong environment with an unpinned SDK — *non-reproducibility*
**When:** 2026-11-26; recurred 2026-12-15.
**What:** `make baseline` and the notebook were run in conda `base` instead of the project environment. The notebook first failed with `ModuleNotFoundError: tenacity`, and the A₀ baseline ran with `anthropic` 1.6.0 instead of the pinned 1.8.0. On 2026-12-15 `pytest` outside the environment failed with `No module named 'mcp'`.
**Code:** the SDK version is now recorded at `src/atmflux/baseline_a0.py:137`, `agent_runs.py:201` and `open_task.py:127`.
**Fix:** every result JSON records the SDK version, and the A₀ discrepancy is disclosed in the README and the paper. The A₀ run was not repeated: it is a no-tools baseline, and the SDK version does not change the model.
**Test:** none checks the environment; `REPRODUCIBILITY.md` gives the one-command setup.

## 5. A₀ baseline claims the Super-K spectra are "oscillation-corrected" — *hallucination*
**When:** 2026-11-26 (model under study: `claude-opus-5-5`, no tools).
**What:** 0 of 15 answers fall within 2 % of R_C. Thirteen gave R = 0.87–1.00, and eight of those justified it by stating that the unfolded spectra are oscillation-corrected. That is false: Richard *et al.* unfold with an oscillated flux, and the ν_μ deficit is visible in the spectra. The stated R_err covered the difference in only 1 of 15 answers.
**Code:** none (model output, `results/a0_baseline.json`).
**Fix:** this is a result, reported in the README and the paper. Layer A gives the model the real data through tools, and it reaches 45/45.
**Test:** `test_prompts_never_contain_published_values`, `test_parse_final_json_takes_the_last_block` (the plumbing; model output is not unit-testable).

## 6. AI assistant over-interpreted A₀ and miscounted — *hallucination*
**When:** 2026-11-26 (Claude Code, development assistant).
**What:** the first draft of the A₀ summary claimed the model "tries to compute but is biased toward R ≈ 1", which 15 answers cannot show. It also said R_err covered the difference in 2 of 15 answers; the correct count is 1. I caught it by questioning the claim and recounting.
**Code:** README A₀ section; `claim_trace` row 20.
**Fix:** the text was rewritten to state only what the data support, and the count was recomputed from `results/a0_baseline.json`. Since then every number in the README and the paper is traced in `claim_trace_aguilar_mayorga.md`.
**Test:** none (prose).

## 7. MCP tool errors reached the model only as "Error executing tool" — *silent failure*
**When:** 2026-12-14, while testing the server before any agent run.
**What:** cross-field argument checks raised `ValueError`, which the MCP SDK wraps as an unexpected error. The model saw only `Error executing tool <name>`, not *why*, so it could not correct its arguments.
**Code:** `src/atmflux/mcp_server.py:42` (import), `:164`, `:203` and the following checks (`raise ToolError(...)`).
**Fix:** the server raises the SDK's `ToolError`, so the message reaches the model with `is_error = True` (commit `3559143`).
**Test:** `test_cross_field_errors_explain_the_fix` (also asserts the error is not the generic wrapper), `test_stdio_round_trip`, `test_invalid_arguments_reach_the_model_as_errors`.

## 8. Haiku 4.5 exhausted its tool budget and invented the prediction — *hallucination*
**When:** 2026-12-15, part 2 (model under study: `claude-haiku-4-5`, no thinking).
**What:** in 8 of 12 runs Haiku 4.5 requested more tool calls than the budget of 10. The client refused the extra calls, and the model then "estimated" the Honda ν_e integrals itself. In one run (multi-GeV, counterfactual, run 1) it reported R = 0.488, while its own intermediates give 0.925. Real-data R ranged from 0.33 to 1.19.
**Code:** budget enforcement `src/atmflux/agent_runs.py:171`; checks in `src/atmflux/analyze_open.py` (`arithmetic_ok`, 1 %; provenance of the intermediates, 0.5 %).
**Fix:** this is a result. The runs are flagged in `results/open_analysis.json` (`over_budget`, `pred_from_tools`, `arithmetic_ok`), and the paper reports Haiku 4.5 as erratic.
**Test:** none (model output).

## 9. Haiku 5.5 (high effort) looped until `max_tokens` — *loop*
**When:** 2026-12-15, part 2 (`claude-haiku-5-5`, effort high, multi-GeV, counterfactual, run 1).
**What:** the run stopped at the 32,000-token output limit after only 6 tool calls, with no final answer. Its thinking summary repeatedly re-checks single Super-K bins against Honda without converging. It also asserts a wrong published multi-GeV R ("roughly 0.9 to 1.0"; the published value is 0.702), which is a secondary hallucination.
**Code:** `src/atmflux/open_task.py:53` (configuration, `max_tokens = 32000`); `results/open_runs.log:37`.
**Fix:** the run is kept, recorded as unparsed, and excluded from the R statistics. Results are reported as "71/72 complete".
**Test:** none (model output).

## 10. Haiku 5.5 applied oscillations by hand, changing the definition of R — *hallucination* (misapplied physics)
**When:** 2026-12-15, part 2.
**What:** in 3 of 12 Haiku 5.5 counterfactual runs, and in none of the 36 real-data runs or any other model, the model computed R ≈ 0.34–0.42. It then multiplied the Honda ν_μ prediction by a survival probability it estimated by hand, and reported 0.46–0.56. In one run it says why: the honest value "is implausibly low for the known sub-GeV double ratio". R is defined against the unoscillated prediction, so this answers a different question. The category fits imperfectly: the arithmetic is right, but the assumption was changed to match an expectation.
**Code:** `src/atmflux/analyze_open.py:62` (`OSCILLATION_APPLIED`, coded by hand after reading every oscillation decision).
**Fix:** this is a finding, reported in the paper (Sec. III E) with the model's own words.
**Test:** none (hand coding, documented in the claim trace).

## 11. AI assistant wrote slide claims not checked against the data — *hallucination*
**When:** 2026-12-15 (Claude Code, development assistant).
**What:** the draft slides said "all capable configs add ν̄ and pick an energy range matched to the Super-K bins" (the data show 70/71, and the ranges are not always matched). They also gave Haiku 5.5 high "3/6" without noting the cut-off answer, and "R ≈ 0.35–0.42" instead of 0.34–0.42.
**Code:** presentation sources (kept outside the repository).
**Fix:** each count was recomputed from `results/open_analysis.json` before the slides were compiled. The paper's numbers were checked the same way and traced in the claim trace (rows 23–33).
**Test:** none (prose).

## 12. Figures are not byte-reproducible, and a planned `.gitignore` rule would have hidden a result — *non-reproducibility*
**When:** 2026-11-26 and 2026-12-15.
**What:**
- Re-running `make reproduce` and the analyses gives byte-identical JSON, but the PDFs (which embed a timestamp) and `results/run_log.jsonl` (which logs times) change. These were restored with `git restore` so the stored figures match the paper.
- In the same step, a planned generic `*.log` rule in `.gitignore` would have silently untracked `results/open_runs.log`. I noticed and dropped it.
**Code:** `savefig` without fixed metadata at `src/atmflux/proposal_figure.py:72`, `analyze_agent.py:233`, `analyze_open.py:270` and `:296`.
**Fix:** none for the PDF timestamps. The numbers are what the reproduction check compares, and they are byte-identical. The `.gitignore` uses explicit paths only.
**Test:** `test_output_is_deterministic` (guards `R_values.json`, not the figures).

---

## Guarded against but never observed

- **Missing field in an input.** It becomes a logged NaN sentinel (NULL in SQLite), never 0, which would give a bin infinite weight. Tests: `test_missing_field_becomes_logged_sentinel`, `test_sentinel_is_null_in_sqlite`.
- **Unit error (m⁻² vs cm⁻², Φ vs E²Φ) or missing ν̄.** The ν_e sanity check (0.8–1.2 per bin) stops the run. Tests: `test_nue_agrees_without_oscillation`, `test_input_tables`.
- **Context overflow in the development assistant.** The Claude Code sessions reached their context limit about seven times and were summarized automatically. I found no error traceable to a summary, but it is a risk: decisions made before a summary can be lost. The claim trace and this repository, rather than the conversation, are the record.
