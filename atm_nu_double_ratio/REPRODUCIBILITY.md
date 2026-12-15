# Reproducibility

This file lists every source of randomness or variation in the pipeline and how each one is controlled. The guiding rule: **everything that can be deterministic is deterministic; everything that cannot be (model output) is recorded in full and re-analysed offline.**

## One command

```bash
git clone git@github.com:Andrea-Mayorga/ai-physics-Aguilar-Mayorga-hwk1.git
cd ai-physics-Aguilar-Mayorga-hwk1/atm_nu_double_ratio
pip install -r requirements.txt        # or: conda env create -f environment.yml
make reproduce                         # layer C: R values and Fig. 1 of the paper (< 2 s, no network, no API key)
```

Expected: `results/R_values.json` with R_sub = 0.595 (σ weighting, error 0.069–0.141) and R_multi = 0.701 (0.077–0.172), and `results/R_comparison.pdf` (Fig. 1 of the paper).

The other figures and numbers in the paper come from stored model runs, re-analysed without any API call:

```bash
make analysis        # part 1: results/agent_analysis.json, results/agent_summary.pdf (Fig. 2)
make open-analysis   # part 2: results/open_analysis.json, open_decisions.md, open_summary.pdf (Fig. 3), open_topics.pdf
make test            # 55 offline tests
make paper           # compile paper/paper_final_aguilar_mayorga.pdf (needs pdflatex with RevTeX 4.2)
```

These three targets were checked on a fresh clone on 2026-12-15. The JSON outputs were byte-identical to the committed ones, and the 55 tests passed.

## Sources of randomness and how they are controlled

| # | Source | Where | Control |
|---|---|---|---|
| 1 | **Input data change upstream** (HEPData record or Honda file revised, truncated download) | `data/`, `data_pipeline_aguilar_mayorga.py` | Inputs are committed. Their SHA-256 is registered in `data/provenance.json`. `make reproduce` stops if a hash differs or the `.gz` is truncated. `make pipeline-refresh` downloads again and rejects bytes whose hash differs. Re-downloaded on 2026-11-25: byte-identical to the 2026-10-13 copies. |
| 2 | **Numerical results of layer C** | `double_ratio.py`, `reproduce.py` | Fully deterministic: no random numbers, so there is **no seed to set**. `test_output_is_deterministic` checks byte-identical output. The SHA-256 of `R_values.json` is in the README. |
| 3 | **Library versions** (NumPy summation order, Matplotlib rendering) | `requirements.txt`, `environment.yml` | Every package is pinned. Tested with Python 3.11.16 on macOS. Other NumPy versions may change the last float digits; the documented values are given to ±0.001. |
| 4 | **Model sampling** (Claude API) | `baseline_a0.py`, `agent_runs.py`, `open_task.py` | **Cannot be seeded.** The API offers no seed, and the models used (Claude 5.5 family) reject `temperature` and the other sampling parameters, so `temperature=0` is not available. The model answers are the data of this study; their variability is part of the measurement (3 runs per cell). Control is by **complete recording**: model ID, effort, thinking mode, `max_tokens`, SDK version, the exact prompt, every tool call and tool result, the thinking summary, the final answer and token usage are stored in `results/a0_baseline.json`, `agent_runs.json`, `agent_ablation.json`, `open_runs.json` and `open_memory.json`. No fallback model was used, so every answer comes from the model named. |
| 5 | **Model version drift** (a model ID served differently later) | same | The model IDs and run dates (UTC) are recorded. Re-running `make agent` or `make open` will give *statistically similar*, not identical, answers. The paper's numbers come from the stored runs, not from new ones. |
| 6 | **Analysis of model output** | `analyze_agent.py`, `analyze_open.py` | Deterministic: fixed regular expressions for topics and flags, fixed thresholds (2 % for part 1; 0.6 ± 0.1 for the counterfactual; 1 % and 0.5 % for arithmetic and provenance checks). The only hand-coded item, which runs applied oscillations to the prediction, is a fixed list in the code (`OSCILLATION_APPLIED`), so re-running gives the same output. |
| 7 | **Hidden counterfactual** | `mcp_server.py` (`ATMFLUX_SK_NUMU_SCALE`) | The factor is exactly 0.6, set by an environment variable for the run only. Data files are never modified. `test_open_task.py` checks that R scales by exactly 0.6, that relative errors are kept, and that nothing in the tool output reveals it. |
| 8 | **Parallel execution order** of API calls | `agent_runs.py`, `open_task.py` (asyncio) | Results are keyed by configuration, sample, condition and run index, not by completion order. `results/open_runs.log` records the order in which runs finished. |
| 9 | **Secrets** | `.env` (git-ignored) | The API key is read from the environment or a git-ignored `.env`. Nothing in the repository needs it except the API targets (`make baseline`, `agent`, `open`, `open-memory`). |

## What a reader without an API key can and cannot reproduce

- **Can:** every number and figure in the paper, through `make reproduce`, `make analysis` and `make open-analysis`, from the committed inputs and stored runs.
- **Cannot:** new model answers identical to the stored ones (row 4). Re-running costs about 1.4 USD (A₀), about 4 USD (part 1: 308k input + 149k output tokens at Opus 5.5 list prices) and about 6.3 USD (part 2) at list prices.
