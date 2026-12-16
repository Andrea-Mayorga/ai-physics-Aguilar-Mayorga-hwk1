# AI Tools & Ethics Statement

Andrea Alejandra Aguilar Mayorga, PHYS 7440 final project, December 2026.

## Which AI tools I used

- **Claude Code** (Anthropic), desktop app, with the model `claude-opus-5-5`, mostly at medium effort (November–December 2026), and **claude.ai** for the proposal and early planning (October–November 2026).
- **Models under study** (these are the subject of the research, not assistants): `claude-haiku-4-5`, `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5`. I called them through the Anthropic API with the `anthropic` Python SDK 1.8.0 (1.6.0 for the A₀ baseline), and they reached the data through my MCP server (`mcp` 2.2.0).

## What I used them for

- **Decisions I made myself:** the research question, the physics definitions (samples, weighting, error bounds), the P/C/A layer design and the pre-registered criterion for part 1. I also decided to redesign part 2 after part 1 turned out to be easy, chose its three probes (open task, hidden counterfactual, memory), and wrote the interpretation and conclusions.
- **What Claude Code helped with:** writing and debugging the Python package, the tests, the data pipeline, the MCP server, the run and analysis scripts, the figures, the slides, and drafts of the README, this statement and the paper. I revised all of these.

## How I verified the outputs

- **Layer C uses no AI at run time** and agrees within 1σ with the published Kamiokande and Super-K double ratios.
- **55 offline tests** check:
  - input sizes and units;
  - physical limits (R = 1 when data equal the prediction; no oscillation at zero path length; ν_e agreement);
  - that composing the tool outputs reproduces R_C to 10⁻¹²;
  - that the hidden counterfactual scales R by exactly 0.6 and cannot be seen in the tool output;
  - that no prompt contains a published value.
- **Every quantitative claim** in the paper and the README is traced to an output file and key in `claim_trace_aguilar_mayorga.md`.
- **Every model quote in the paper** I read myself in the stored run records.
- **The "oscillation applied" coding** I did by hand, after reading every oscillation decision.

## Limitations a reader should know

- **The assistant belongs to the family it evaluates.** The assistant that helped me build the evaluation (Claude) is from the same model family as the models I evaluate. Its suggestions for prompt wording and tool descriptions could favour that family; for example, the integration tool offers exactly the two weightings that I knew about. I fixed the part-1 criterion before any agent run to limit this, but part 2 was designed after seeing part 1 and is exploratory.
- **I did not write every line of code by hand.** I reviewed the code and take responsibility for it. A bug in code shared by layer C and the tools would affect both; the C-vs-P comparison and the tests reduce, but cannot exclude, this risk.
- **Model runs cannot be seeded.** The answers are reproducible only as stored records, not as new calls.
- **Data and secrets.** I used only public data. The API key was never committed: it lives in a git-ignored `.env`.
