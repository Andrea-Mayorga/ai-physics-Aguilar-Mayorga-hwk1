"""Layer A client, tested without the API: an ideal agent that uses the client's own MCP
plumbing (stdio server, tool conversion, call_mcp) must reproduce R_C for every template."""

import asyncio
import json
import math

from mcp import Client

from atmflux.agent_runs import (TEMPLATES, call_mcp, prompt_for, reference_values, score,
                                server_params, to_anthropic_tools)

CALLS = [("sk", "numu"), ("sk", "nue"), ("honda", "numu"), ("honda", "numubar"),
         ("honda", "nue"), ("honda", "nuebar")]


def test_templates_are_frozen_and_unique():
    assert len(TEMPLATES) == 15 and len({t[0] for t in TEMPLATES}) == 15


def test_prompts_contain_no_published_value():
    for t in TEMPLATES:
        text = prompt_for(*t[1:])
        for published in ("0.658", "0.702", "0.60", "0.57"):
            assert published not in text


def test_ideal_agent_reproduces_layer_c():
    refs = reference_values()

    async def session():
        async with Client(server_params()) as client:
            tools = to_anthropic_tools(await client.list_tools())
            assert {t["name"] for t in tools} == {"get_sk_spectrum", "get_honda_flux",
                                                  "integrate_spectrum"}
            out = {}
            for tid, lo, hi, w, corr in TEMPLATES:
                d = {}
                for source, flavor in CALLS:  # exactly the 6-call budget
                    text, is_error = await call_mcp(client, "integrate_spectrum", {
                        "source": source, "flavor": flavor, "e_min_gev": lo, "e_max_gev": hi,
                        "weighting": w})
                    assert not is_error, text
                    d[source + flavor] = json.loads(text)
                key = "error_uncorrelated" if corr == "none" else "error_fully_correlated"
                mu, e = d["sknumu"]["integral"], d["sknue"]["integral"]
                mu_p = d["hondanumu"]["integral"] + d["hondanumubar"]["integral"]
                e_p = d["hondanue"]["integral"] + d["hondanuebar"]["integral"]
                r = (mu / e) / (mu_p / e_p)
                out[tid] = (r, r * math.hypot(d["sknumu"][key] / mu, d["sknue"][key] / e))
            return out

    for tid, (r, err) in asyncio.run(session()).items():
        assert math.isclose(r, refs[tid]["R"], rel_tol=1e-12)
        assert math.isclose(err, refs[tid]["R_err"], rel_tol=1e-12)


def test_invalid_arguments_reach_the_model_as_errors():
    async def session():
        async with Client(server_params()) as client:
            return await call_mcp(client, "integrate_spectrum", {
                "source": "sk", "flavor": "numubar", "e_min_gev": 0.1, "e_max_gev": 1.33,
                "weighting": "flux"})
    text, is_error = asyncio.run(session())
    assert is_error and "nu + anti-nu combined" in text


def test_score_uses_two_percent_of_r_c():
    ref = {"R": 0.6, "R_err": 0.07}
    ok = score({"final_text": '```json\n{"R": 0.611}\n```'}, ref)
    bad = score({"final_text": '```json\n{"R": 0.613}\n```'}, ref)
    none = score({"final_text": "no json"}, ref)
    assert ok["within_2pct"] and not bad["within_2pct"] and not none["within_2pct"]
