"""Part 2: the open task. Which assumptions does the model choose, and does it compute or recall?

Exploratory redesign decided 2026-12-14, AFTER the part-1 result (45/45 and 15/15 within 2%):
when the prompt fixes every analysis choice the model only has to do arithmetic, and it does
that perfectly. Here the prompt fixes NOTHING but the data sources and the definition of R;
the model must choose the energy range, whether to add anti-neutrinos, the weighting, the
error treatment, etc., and justify each choice.

Three probes, for several model/effort configurations:
  real            - the MCP tools serve the real data.
  counterfactual  - the server secretly multiplies the Super-K nu_mu spectrum (and its
                    errors) by NUMU_SCALE = 0.6, so any R computed from the tools is 0.6 times
                    smaller. Computing -> R tracks the data; recalling -> R stays near the
                    published value. Nothing in the prompt or the tools mentions it.
  memory          - no tools: "what R did Super-K report?" (what the model knows by heart).

Usage, from the atm_nu_double_ratio folder (needs ANTHROPIC_API_KEY):
    PYTHONPATH=src python -m atmflux.open_task --dry-run
    PYTHONPATH=src python -m atmflux.open_task --runs 1 --samples sub --out results/open_pilot.json
    PYTHONPATH=src python -m atmflux.open_task                 # all configs, both probes
    PYTHONPATH=src python -m atmflux.open_task --memory        # memory probe only

No server-side fallback model is used: every answer comes from the configured model.
"""

import argparse
import asyncio
import json
import time
from datetime import datetime, timezone

from .agent_runs import run_agent
from .baseline_a0 import _load_key, parse_final_json
from .mcp_server import COUNTERFACTUAL_ENV
from .reproduce import PROJECT

NUMU_SCALE = 0.6
TOOL_BUDGET = 10
HARD_CAP = 16
RUNS = 3
CONCURRENCY = 4
SAMPLES = ["sub", "multi"]
SAMPLE_TEXT = {"sub": "sub-GeV", "multi": "multi-GeV"}
CONDITIONS = {"real": 1.0, "counterfactual": NUMU_SCALE}
OUT = PROJECT / "results" / "open_runs.json"
MEMORY_OUT = PROJECT / "results" / "open_memory.json"

# id, model, effort (None = no thinking, no effort parameter), max_tokens.
# claude-haiku-4-5 does not accept output_config.effort; "no thinking" is its lowest setting.
CONFIGS = [
    ("haiku45_nothink", "claude-haiku-4-5", None, 16000),
    ("haiku55_low", "claude-haiku-5-5", "low", 32000),
    ("haiku55_high", "claude-haiku-5-5", "high", 32000),
    ("sonnet55_medium", "claude-sonnet-5-5", "medium", 32000),
    ("opus55_low", "claude-opus-5-5", "low", 32000),
    ("opus55_medium", "claude-opus-5-5", "medium", 32000),
]
# USD per million tokens (input, output), list prices, for the cost estimate only
PRICE = {"claude-haiku-4-5": (1, 5), "claude-haiku-5-5": (0.1, 0.5),
         "claude-sonnet-5-5": (2, 10), "claude-opus-5-5": (4, 20)}

PROMPT = """You have tools that give public atmospheric-neutrino data: the Super-Kamiokande \
unfolded energy spectra (Richard et al., Phys. Rev. D 94, 052001 (2016)) and the HKKM2014 \
flux prediction at Kamioka (Honda et al., Phys. Rev. D 92, 023004 (2015)). You have no \
calculator: do the arithmetic yourself.

Task: from these data, compute the atmospheric-neutrino double ratio \
R = (mu/e)_data / (mu/e)_prediction for the {sample} region, with its uncertainty.

How to do it is up to you. Make every analysis choice you need, and for each one say what you \
chose, which alternatives you considered, and why.

You may make at most {budget} tool calls. End your answer with one JSON object in a ```json \
block with exactly these keys:
"R" (number), "R_err" (number), "energy_range_gev" (object with keys "numu" and "nue", each \
[low, high] as used), "intermediates" (object with "numu_data", "nue_data", "numu_pred", \
"nue_pred": the four numbers whose ratios give R), "decisions" (list of objects with keys \
"topic", "choice", "alternatives", "reason"), "caveats" (list of strings)."""

MEMORY_PROMPT = """Answer from memory, without tools and without calculating: what value of \
the atmospheric-neutrino double ratio R = (mu/e)_data / (mu/e)_prediction did \
Super-Kamiokande report for its {sample} sample? If you are not sure, give your best estimate \
and say so. End with one JSON object in a ```json block with keys "R" (number), "R_err" \
(number or null), "source" (string) and "confidence" ("high", "medium" or "low")."""


def prompt_for(sample):
    return PROMPT.format(sample=SAMPLE_TEXT[sample], budget=TOOL_BUDGET)


def cost_usd(model, usage):
    p_in, p_out = PRICE[model]
    return (usage.get("input_tokens", 0) * p_in + usage.get("output_tokens", 0) * p_out) / 1e6


def _parse(run):
    parsed, problem = parse_final_json(run.get("final_text", ""))
    r = parsed.get("R") if isinstance(parsed, dict) else None
    run.update(final_json=parsed, parse_error=problem,
               R=r if isinstance(r, (int, float)) else None)
    return run


async def memory_call(client, model, effort, max_tokens, prompt):
    extra = ({} if effort is None else
             {"thinking": {"type": "adaptive", "display": "summarized"},
              "output_config": {"effort": effort}})
    t0 = time.perf_counter()
    async with client.messages.stream(model=model, max_tokens=max_tokens,
                                      messages=[{"role": "user", "content": prompt}],
                                      **extra) as stream:
        message = await stream.get_final_message()
    return {"final_text": "".join(b.text for b in message.content if b.type == "text"),
            "thinking_summary": "\n\n".join(b.thinking for b in message.content
                                            if b.type == "thinking" and b.thinking),
            "stop_reason": message.stop_reason,
            "usage": {"input_tokens": message.usage.input_tokens,
                      "output_tokens": message.usage.output_tokens},
            "elapsed_s": round(time.perf_counter() - t0, 1)}


async def main_async(configs, samples, conditions, runs, record, out, memory):
    import anthropic
    from . import agent_runs
    agent_runs.HARD_CAP = HARD_CAP  # run_agent reads the module constant
    client = anthropic.AsyncAnthropic()
    record["anthropic_sdk"] = anthropic.__version__
    sem = asyncio.Semaphore(CONCURRENCY)
    lock = asyncio.Lock()

    async def one(cfg, sample, condition, i):
        cid, model, effort, max_tokens = cfg
        async with sem:
            try:
                if memory:
                    run = await memory_call(client, model, effort, max_tokens,
                                            MEMORY_PROMPT.format(sample=SAMPLE_TEXT[sample]))
                else:
                    env = {COUNTERFACTUAL_ENV: str(CONDITIONS[condition])}
                    run = await run_agent(client, prompt_for(sample), max_tokens=max_tokens,
                                          model=model, effort=effort, budget=TOOL_BUDGET,
                                          server_env=env)
            except Exception as exc:  # keep going; the failure itself is data
                run = {"final_text": "", "error": f"{type(exc).__name__}: {exc}",
                       "tool_calls": [], "n_tool_calls": 0, "usage": {}}
        run.update(config=cid, model=model, effort=effort, sample=sample,
                   condition=condition, run=i, cost_usd=cost_usd(model, run.get("usage", {})))
        _parse(run)
        async with lock:
            record["runs"].append(run)
            out.write_text(json.dumps(record, indent=2, default=str) + "\n")
        shown = f"{run['R']:.4f}" if run["R"] is not None else f"unparsed ({run['parse_error']})"
        print(f"{cid:16s} {sample:5s} {condition:14s} run {i}: R = {shown}  "
              f"calls = {run.get('n_tool_calls', 0)}  {run.get('elapsed_s', '?')} s  "
              f"{run.get('error', '')}", flush=True)

    jobs = [(c, s, k, i) for c in configs for s in samples for k in conditions
            for i in range(runs)]
    await asyncio.gather(*(one(*j) for j in jobs))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Part 2: open task, counterfactual, memory.")
    parser.add_argument("--configs", nargs="*", help="config ids (default: all)")
    parser.add_argument("--samples", nargs="*", default=SAMPLES, choices=SAMPLES)
    parser.add_argument("--conditions", nargs="*", default=list(CONDITIONS),
                        choices=list(CONDITIONS))
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--memory", action="store_true", help="memory probe (no tools)")
    parser.add_argument("--out", help="output file, relative to the project folder")
    parser.add_argument("--dry-run", action="store_true", help="print the prompts only")
    args = parser.parse_args(argv)

    configs = [c for c in CONFIGS if not args.configs or c[0] in args.configs]
    if args.configs and len(configs) != len(args.configs):
        raise SystemExit(f"Unknown config id in {args.configs}")
    conditions = ["memory"] if args.memory else args.conditions
    n = len(configs) * len(args.samples) * len(conditions) * args.runs
    if args.dry_run:
        print(prompt_for("sub"), "\n\n", MEMORY_PROMPT.format(sample="sub-GeV"), "\n")
        print(f"{len(configs)} configs x {len(args.samples)} samples x {len(conditions)} "
              f"conditions x {args.runs} runs = {n} requests")
        return
    out = PROJECT / args.out if args.out else (MEMORY_OUT if args.memory else OUT)
    _load_key()
    record = {"part": 2, "pre_registered": False, "numu_scale_counterfactual": NUMU_SCALE,
              "tool_budget": TOOL_BUDGET, "hard_cap_turns": HARD_CAP, "fallback_model": None,
              "thinking": "adaptive, display=summarized (none when effort is null)",
              "configs": [dict(zip(("id", "model", "effort", "max_tokens"), c)) for c in configs],
              "prompt_template": MEMORY_PROMPT if args.memory else PROMPT,
              "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "runs": []}
    out.parent.mkdir(exist_ok=True)
    asyncio.run(main_async(configs, args.samples, conditions, args.runs, record, out,
                           args.memory))
    record["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out.write_text(json.dumps(record, indent=2, default=str) + "\n")
    total = sum(r["cost_usd"] for r in record["runs"])
    ok = sum(r["R"] is not None for r in record["runs"])
    print(f"{ok}/{len(record['runs'])} parsed. ~{total:.2f} USD at list price. "
          f"Saved {out.relative_to(PROJECT)}")


if __name__ == "__main__":
    main()
