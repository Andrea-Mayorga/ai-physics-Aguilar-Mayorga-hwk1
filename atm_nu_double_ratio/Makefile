# Run from this folder. PYTHON can be overridden: make reproduce PYTHON=/path/to/python
PYTHON ?= python

.PHONY: reproduce test server-test agent agent-dry analysis open open-memory open-analysis pipeline pipeline-refresh baseline notebook paper clean

reproduce:  ## Verify inputs, compute R (layer C), compare with P, write results/
	PYTHONPATH=src $(PYTHON) -m atmflux.reproduce

test:  ## Physics and reproducibility tests
	$(PYTHON) -m pytest -q

server-test:  ## MCP server atmflux-mcp: call every tool once, no LLM, no network
	PYTHONPATH=src $(PYTHON) -m atmflux.mcp_server --test

agent-dry:  ## Layer A: freeze and print the 15 templates with R_C, no API call
	PYTHONPATH=src $(PYTHON) -m atmflux.agent_runs --dry-run

agent:  ## Layer A: 15 templates x 3 runs with the MCP tools (needs ANTHROPIC_API_KEY)
	PYTHONPATH=src $(PYTHON) -m atmflux.agent_runs

analysis:  ## Layer A vs C and baselines: Wilson interval, failure classes, key figure (no API)
	PYTHONPATH=src $(PYTHON) -m atmflux.analyze_agent

open:  ## Part 2 (exploratory): open task, real + hidden counterfactual, 6 model/effort configs (API)
	PYTHONPATH=src $(PYTHON) -m atmflux.open_task

open-memory:  ## Part 2: memory probe, no tools, same 6 configs (API)
	PYTHONPATH=src $(PYTHON) -m atmflux.open_task --memory

open-analysis:  ## Part 2: choices, consistency, counterfactual tracking, figures (no API)
	PYTHONPATH=src $(PYTHON) -m atmflux.analyze_open

pipeline:  ## Data ingestion: verify raw cache (download only if needed), SQLite cache, provenance
	PYTHONPATH=src $(PYTHON) -m atmflux.data_pipeline_aguilar_mayorga

pipeline-refresh:  ## Same, downloading every input again from its original source
	PYTHONPATH=src $(PYTHON) -m atmflux.data_pipeline_aguilar_mayorga --refresh

baseline:  ## A0 baseline: 15 API calls (needs ANTHROPIC_API_KEY)
	PYTHONPATH=src $(PYTHON) -m atmflux.baseline_a0

notebook:  ## Re-execute the lab notebook in place (the kernel uses the same Python as $(PYTHON))
	PATH="$$(dirname "$$(command -v $(PYTHON))"):$$PATH" $(PYTHON) -m jupyter nbconvert --to notebook --execute --inplace lab_notebook_aguilar_mayorga.ipynb

paper:  ## Compile the paper (needs pdflatex with RevTeX 4.2); figures are read from results/
	cd paper && pdflatex -interaction=nonstopmode -halt-on-error paper_final_aguilar_mayorga.tex >/dev/null && pdflatex -interaction=nonstopmode -halt-on-error paper_final_aguilar_mayorga.tex | tail -1

clean:  ## Remove generated outputs (inputs in data/ are never touched)
	rm -f results/R_values.json results/run_log.jsonl results/R_comparison.pdf
