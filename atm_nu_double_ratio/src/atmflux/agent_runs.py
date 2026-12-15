"""Layer A: the agent (claude-opus-5-5) composes R from the atmflux-mcp tools.

Usage, from the atm_nu_double_ratio folder (needs ANTHROPIC_API_KEY in the environment
or in a git-ignored .env file):
    PYTHONPATH=src python -m atmflux.agent_runs --dry-run          # prompts + R_C, no API call
    PYTHONPATH=src python -m atmflux.agent_runs --only sub_sigma_none --runs 1   # pilot
    PYTHONPATH=src python -m atmflux.agent_runs                    # 15 templates x 3 runs = 45

Each request launches the MCP server as a subprocess over stdio, hands its three tools to
the model, and loops until the model gives a final answer. The model has NO calculator and
NO published value (layer P): it must sum nu + nubar for Honda, pick the arguments, form the
ratios and propagate the errors itself. Every tool call (arguments, result, is_error) and
the thinking summary are logged in results/agent_runs.json, saved after every request.

Budget: the prompt allows 6 tool calls (2 Super-K + 4 Honda integrals are enough). Calls
beyond 6 get an is_error result asking for the final answer and the run is flagged
over_budget; after HARD_CAP model turns the run stops. No server-side fallback model is
used, so every answer comes from claude-opus-5-5; a refusal is logged as a failure.
"""

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone

from .baseline_a0 import MODEL, WEIGHTING_TEXT, _load_key, parse_final_json
from .double_ratio import double_ratio
from .reproduce import PROJECT, load_inputs

EFFORT = "medium"  # same as A0, recorded explicitly (it is this model's default)
MAX_TOKENS = 32000
RUNS = 3
TOOL_BUDGET = 6
HARD_CAP = 12  # model turns per request
CONCURRENCY = 3
OUT = PROJECT / "results" / "agent_runs.json"
PROMPTS_OUT = PROJECT / "results" / "agent_prompts.json"

# Exploratory ablation, decided AFTER the main 45/45 result (not pre-registered): the same
# model and prompts without integrate_spectrum, so it must integrate the raw spectra itself.
# The 5 templates are the ones that match the A0 requests. A legitimate alternative Honda
# integration (true integral instead of the grid-point average) moves R by at most 1.1%.
ABLATION_TEMPLATES = ["sub_sigma_none", "multi_sigma_none", "sub_flux_none",
                      "multi_flux_none", "all_sigma_none"]
ABLATION_OUT = PROJECT / "results" / "agent_ablation.json"
ABLATION_MAX_TOKENS = 64000

# id, e_min (GeV), e_max (GeV), weighting, error correlation. Frozen 2026-12-14.
TEMPLATES = [
    ("sub_sigma_none", 0.1, 1.33, "sigma", "none"),
    ("sub_sigma_full", 0.1, 1.33, "sigma", "full"),
    ("sub_flux_none", 0.1, 1.33, "flux", "none"),
    ("sub_flux_full", 0.1, 1.33, "flux", "full"),
    ("multi_sigma_none", 1.33, 30.0, "sigma", "none"),
    ("multi_sigma_full", 1.33, 30.0, "sigma", "full"),
    ("multi_flux_none", 1.33, 30.0, "flux", "none"),
    ("multi_flux_full", 1.33, 30.0, "flux", "full"),
    ("all_sigma_none", 0.1, 30.0, "sigma", "none"),
    ("all_flux_full", 0.1, 30.0, "flux", "full"),
    ("mid_sigma_none", 0.5, 5.0, "sigma", "none"),
    ("high_sigma_none", 3.0, 30.0, "sigma", "none"),
    ("low_flux_none", 0.2, 0.7, "flux", "none"),
    ("one_ten_flux_full", 1.0, 10.0, "flux", "full"),
    ("wide_sigma_full", 0.1, 100.0, "sigma", "full"),
]
CORRELATION_TEXT = {
    "none": "treat the Super-K errors as uncorrelated between energy bins (combine them in "
            "quadrature within each flavour)",
    "full": "treat the Super-K errors as fully correlated between energy bins within each "
            "flavour (add them linearly within each flavour)",
}
PROMPT = """You have tools that give public atmospheric-neutrino data and integrals of it. \
You have no calculator: do the arithmetic yourself.

Inputs:
- Measured: the Super-Kamiokande unfolded energy spectra (Richard et al., Phys. Rev. D 94, \
052001 (2016)), which combine nu and anti-nu of each flavour.
- Predicted: the HKKM2014 flux at Kamioka, solar minimum (Honda et al., Phys. Rev. D 92, \
023004 (2015)), averaged over all directions, without oscillations.

Task: compute the double ratio R = (mu/e)_data / (mu/e)_prediction for neutrino energies \
{e_min} to {e_max} GeV, where mu and e are the integrals over that range of the nu + anti-nu \
flux of each flavour, {weighting_text}. For the uncertainty of R, use only the Super-K errors \
(take the prediction as exact), {correlation_text}, and treat the two flavours as independent.

You may make at most {budget} tool calls. End your answer with one JSON object in a ```json \
block with exactly these keys:
"R" (number), "R_err" (number), "expression" (string), "intermediates" (object with at least \
"numu_data", "numu_data_err", "nue_data", "nue_data_err", "numu_pred", "nue_pred"), \
"assumptions" (list of strings)."""


def prompt_for(e_min, e_max, weighting, correlation):
    return PROMPT.format(e_min=e_min, e_max=e_max, weighting_text=WEIGHTING_TEXT[weighting],
                         correlation_text=CORRELATION_TEXT[correlation], budget=TOOL_BUDGET)


def reference_values():
    """R_C and its error for every template, from the verified inputs (layer C, no AI)."""
    sk, predicted = load_inputs(PROJECT / "data")
    out = {}
    for tid, lo, hi, w, corr in TEMPLATES:
        r, err = double_ratio(sk, predicted, lo, hi, w, corr)
        out[tid] = {"R": float(r), "R_err": float(err)}
    return out


def server_params(extra_env=None):
    from mcp import StdioServerParameters
    env = {"PYTHONPATH": str(PROJECT / "src"), **(extra_env or {})}
    return StdioServerParameters(command=sys.executable, args=["-m", "atmflux.mcp_server"],
                                 cwd=str(PROJECT), env=env)


def to_anthropic_tools(listed):
    """MCP tool list -> Messages API tool definitions (name, description, JSON schema)."""
    return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
            for t in listed.tools]


async def call_mcp(mcp_client, name, args):
    """Run one tool call; return (text, is_error). Schema errors come back as is_error too."""
    try:
        result = await mcp_client.call_tool(name, args)
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        return text, bool(result.is_error)
    except Exception as exc:  # validation errors raised client-side: the model must see them
        return f"{type(exc).__name__}: {exc}", True


async def run_agent(client, prompt, exclude=(), max_tokens=MAX_TOKENS, model=MODEL,
                    effort=EFFORT, budget=TOOL_BUDGET, server_env=None):
    """One request: model <-> MCP tools until a final answer. Returns the run record.

    effort=None means no thinking and no effort parameter (for models such as
    claude-haiku-4-5 that do not accept output_config.effort). server_env is passed to the
    MCP server process (used for the hidden counterfactual of part 2).
    """
    from mcp import Client
    t0 = time.perf_counter()
    calls, thinking, usage = [], [], {"input_tokens": 0, "output_tokens": 0}
    over_budget, stop_reason, final_text = False, None, ""
    extra = ({} if effort is None else
             {"thinking": {"type": "adaptive", "display": "summarized"},
              "output_config": {"effort": effort}})
    async with Client(server_params(server_env)) as mcp_client:
        tools = [t for t in to_anthropic_tools(await mcp_client.list_tools())
                 if t["name"] not in exclude]
        messages = [{"role": "user", "content": prompt}]
        for _turn in range(HARD_CAP):
            async with client.messages.stream(
                model=model, max_tokens=max_tokens, tools=tools, messages=messages, **extra,
            ) as stream:
                message = await stream.get_final_message()
            usage["input_tokens"] += message.usage.input_tokens
            usage["output_tokens"] += message.usage.output_tokens
            stop_reason = message.stop_reason
            thinking += [b.thinking for b in message.content if b.type == "thinking" and b.thinking]
            final_text = "".join(b.text for b in message.content if b.type == "text")
            # pass the content back unchanged (thinking blocks included)
            messages.append({"role": "assistant", "content": message.content})
            if stop_reason != "tool_use":
                break
            results = []
            for block in message.content:
                if block.type != "tool_use":
                    continue
                if len(calls) >= budget:
                    over_budget = True
                    text, is_error = (f"Tool-call budget ({budget}) exhausted. Give your "
                                      "final answer now with the numbers you have."), True
                else:
                    text, is_error = await call_mcp(mcp_client, block.name, block.input)
                calls.append({"name": block.name, "arguments": block.input,
                              "is_error": is_error, "result": text})
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": text, "is_error": is_error})
            messages.append({"role": "user", "content": results})
        else:
            stop_reason = "hard_cap"
    return {"final_text": final_text, "thinking_summary": "\n\n".join(thinking),
            "stop_reason": stop_reason, "tool_calls": calls, "n_tool_calls": len(calls),
            "over_budget": over_budget, "usage": usage,
            "elapsed_s": round(time.perf_counter() - t0, 1)}


def score(run, ref):
    parsed, problem = parse_final_json(run["final_text"])
    r_a = parsed["R"] if parsed else None
    rel = abs(r_a - ref["R"]) / ref["R"] if parsed else None
    run.update(final_json=parsed, parse_error=problem, R_A=r_a, rel_diff=rel,
               within_2pct=bool(rel is not None and rel <= 0.02))
    return run


async def main_async(templates, runs, record, exclude=(), max_tokens=MAX_TOKENS):
    import anthropic
    client = anthropic.AsyncAnthropic()
    record["anthropic_sdk"] = anthropic.__version__
    refs = reference_values()
    sem = asyncio.Semaphore(CONCURRENCY)
    entries = {}
    for tid, lo, hi, w, corr in templates:
        entries[tid] = {"id": tid, "e_min_gev": lo, "e_max_gev": hi, "weighting": w,
                        "correlation": corr, "R_C": refs[tid]["R"], "R_err_C": refs[tid]["R_err"],
                        "prompt": prompt_for(lo, hi, w, corr), "runs": []}
        record["requests"].append(entries[tid])

    async def one(tid, i):
        async with sem:
            entry = entries[tid]
            try:
                run = await run_agent(client, entry["prompt"], exclude, max_tokens)
            except Exception as exc:  # keep going; the failure itself is data
                run = {"final_text": "", "error": f"{type(exc).__name__}: {exc}",
                       "tool_calls": [], "n_tool_calls": 0, "over_budget": False}
            run["run"] = i
            entry["runs"].append(score(run, refs[tid]))
            OUT.write_text(json.dumps(record, indent=2, default=str) + "\n")
            shown = f"{run['R_A']:.4f}" if run["R_A"] is not None else f"unparsed ({run['parse_error']})"
            print(f"{tid:18s} run {i}: R_A = {shown}  R_C = {entry['R_C']:.4f}  "
                  f"calls = {run['n_tool_calls']}  within 2% = {run['within_2pct']}", flush=True)

    await asyncio.gather(*(one(t[0], i) for t in templates for i in range(runs)))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the agent (layer A) on the frozen templates.")
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--only", nargs="*", help="template ids to run (default: all 15)")
    parser.add_argument("--out", help="output file (default results/agent_runs.json)")
    parser.add_argument("--dry-run", action="store_true", help="print prompts and R_C only")
    parser.add_argument("--ablation", action="store_true",
                        help="exploratory: no integrate_spectrum, the 5 A0-matched templates")
    args = parser.parse_args(argv)

    if args.ablation and not args.only:
        args.only = ABLATION_TEMPLATES
    templates = [t for t in TEMPLATES if not args.only or t[0] in args.only]
    if args.only and len(templates) != len(args.only):
        raise SystemExit(f"Unknown template id in {args.only}")
    refs = reference_values()
    frozen = {"frozen_utc": "2026-12-14", "model": MODEL, "tool_budget": TOOL_BUDGET,
              "templates": [{"id": t[0], "e_min_gev": t[1], "e_max_gev": t[2], "weighting": t[3],
                             "correlation": t[4], "prompt": prompt_for(*t[1:])} for t in TEMPLATES]}
    PROMPTS_OUT.parent.mkdir(exist_ok=True)
    PROMPTS_OUT.write_text(json.dumps(frozen, indent=2) + "\n")
    if args.dry_run:
        for t in templates:
            print(f"--- {t[0]}  R_C = {refs[t[0]]['R']:.4f} +- {refs[t[0]]['R_err']:.4f}")
        print(f"\n{prompt_for(*templates[0][1:])}\n")
        print(f"{len(templates)} templates x {args.runs} runs = {len(templates) * args.runs} requests")
        return

    global OUT
    exclude = ("integrate_spectrum",) if args.ablation else ()
    max_tokens = ABLATION_MAX_TOKENS if args.ablation else MAX_TOKENS
    if args.ablation:
        OUT = ABLATION_OUT
    if args.out:
        OUT = PROJECT / args.out
    _load_key()
    record = {"model": MODEL, "effort": EFFORT, "thinking": "adaptive, display=summarized",
              "max_tokens": max_tokens, "tools_excluded": list(exclude),
              "pre_registered": not args.ablation, "tool_budget": TOOL_BUDGET, "hard_cap_turns": HARD_CAP,
              "runs_per_request": args.runs, "fallback_model": None,
              "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "prompt_template": PROMPT, "requests": []}
    asyncio.run(main_async(templates, args.runs, record, exclude, max_tokens))
    record["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    OUT.write_text(json.dumps(record, indent=2, default=str) + "\n")
    n = sum(len(e["runs"]) for e in record["requests"])
    ok = sum(r["within_2pct"] for e in record["requests"] for r in e["runs"])
    tokens = [sum(r.get("usage", {}).get(k, 0) for e in record["requests"] for r in e["runs"])
              for k in ("input_tokens", "output_tokens")]
    print(f"{ok}/{n} within 2%. Tokens in/out: {tokens[0]}/{tokens[1]} "
          f"(~{tokens[0] * 4e-6 + tokens[1] * 20e-6:.2f} USD at list price). "
          f"Saved {OUT.relative_to(PROJECT)}")


if __name__ == "__main__":
    main()
