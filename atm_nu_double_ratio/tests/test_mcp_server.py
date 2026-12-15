"""Tests of the MCP server atmflux-mcp (layer A's tools). Run with: make test

Valid calls: the tools return the published bins, and R composed from the tool outputs
equals layer C's R (so a correct agent CAN reach R_C). Error calls: a value outside an
enum is rejected by the schema, and cross-field rules come back as is_error results
whose message tells the model what to fix. One test goes through a real stdio server.
"""

import asyncio
import json
import math
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError

from atmflux import mcp_server
from atmflux.compare import predict
from atmflux.double_ratio import double_ratio
from atmflux.honda import angle_average, read_honda
from atmflux.sk_data import read_sk_table

PROJECT = Path(__file__).parent.parent
DATA = PROJECT / "data"


def call(name, args):
    """Call a tool in-process, as the SDK does for a client (with schema validation)."""
    result = asyncio.run(mcp_server.server.call_tool(name, args))
    return json.loads(result.content[0].text)


@pytest.fixture(scope="module")
def layer_c():
    sk = {"numu": read_sk_table(DATA / "sk_numu_flux.csv"),
          "nue": read_sk_table(DATA / "sk_nue_flux.csv")}
    energies, blocks = read_honda(DATA / "honda2014_kamioka_cosz20_solmin.d.gz")
    predicted = {f: predict(energies, blocks, sk[f], f) for f in sk}
    return sk, predicted, energies, blocks


def test_exactly_three_tools_and_none_computes_r():
    """Design rule: only ingredients. No tool for R, published values or arithmetic."""
    tools = asyncio.run(mcp_server.server.list_tools())
    assert sorted(t.name for t in tools) == ["get_honda_flux", "get_sk_spectrum",
                                             "integrate_spectrum"]
    text = json.dumps([t.model_dump(by_alias=True) for t in tools]).lower()
    for published in ["0.658", "0.702", "0.60 ", "0.57 ", "double ratio", "ashie", "fukuda"]:
        assert published not in text


def test_sk_spectrum_is_the_published_table(layer_c):
    sk = layer_c[0]
    out = call("get_sk_spectrum", {"flavor": "nue"})
    assert out["n_bins"] == 11
    assert out["E2_phi"] == pytest.approx(sk["nue"]["e2phi"].tolist())
    absolute = [p / 100 * y for p, y in zip(out["error_percent"], out["E2_phi"])]
    assert absolute == pytest.approx(sk["nue"]["err"].tolist(), rel=1e-6)


def test_full_zenith_range_equals_angle_average(layer_c):
    _, _, energies, blocks = layer_c
    out = call("get_honda_flux", {"flavor": "numubar"})
    assert out["n_points"] == 101
    assert out["phi"] == pytest.approx(angle_average(blocks, ["numubar"]).tolist(), rel=1e-12)


@pytest.mark.parametrize("e_min, e_max", [(0.1, 1.33), (1.33, 30.0)])
@pytest.mark.parametrize("weighting", ["flux", "sigma"])
@pytest.mark.parametrize("correlation", ["none", "full"])
def test_r_composed_from_tools_equals_layer_c(layer_c, e_min, e_max, weighting, correlation):
    """The agent's job, done right: sum nu + nubar for Honda, form both ratios, propagate."""
    sk, predicted = layer_c[0], layer_c[1]
    r_c, r_c_err = double_ratio(sk, predicted, e_min, e_max, weighting, correlation)

    def integral(source, flavor):
        return call("integrate_spectrum", {"source": source, "flavor": flavor, "e_min_gev": e_min,
                                           "e_max_gev": e_max, "weighting": weighting})

    key = "error_uncorrelated" if correlation == "none" else "error_fully_correlated"
    mu, e = integral("sk", "numu"), integral("sk", "nue")
    mu_pred = integral("honda", "numu")["integral"] + integral("honda", "numubar")["integral"]
    e_pred = integral("honda", "nue")["integral"] + integral("honda", "nuebar")["integral"]
    r_a = (mu["integral"] / e["integral"]) / (mu_pred / e_pred)
    r_a_err = r_a * math.hypot(mu[key] / mu["integral"], e[key] / e["integral"])
    assert r_a == pytest.approx(r_c, rel=1e-12)
    assert r_a_err == pytest.approx(r_c_err, rel=1e-12)


def test_range_used_reports_clipping():
    """Sub-GeV starts at 0.1 GeV, but the nu_mu table starts at 0.251 GeV."""
    out = call("integrate_spectrum", {"source": "sk", "flavor": "numu", "e_min_gev": 0.1,
                                      "e_max_gev": 1.33, "weighting": "sigma"})
    assert out["range_used_gev"] == pytest.approx([0.2512, 1.33], abs=1e-4)


def test_value_outside_enum_is_rejected_by_schema():
    with pytest.raises(ToolError, match="Input should be 'numu' or 'nue'"):
        call("get_sk_spectrum", {"flavor": "nutau"})


def test_missing_required_argument_is_rejected_by_schema():
    """weighting has no default: the agent must choose it."""
    with pytest.raises(ToolError, match="weighting"):
        call("integrate_spectrum", {"source": "sk", "flavor": "numu",
                                    "e_min_gev": 0.1, "e_max_gev": 1.33})


@pytest.mark.parametrize("name, args, message", [
    ("get_honda_flux", {"flavor": "nue", "cosz_min": 0.5, "cosz_max": 0.2},
     "cosz_min .* must be smaller"),
    ("integrate_spectrum", {"source": "sk", "flavor": "numubar", "e_min_gev": 0.1,
                            "e_max_gev": 1.33, "weighting": "flux"}, "nu \\+ anti-nu combined"),
    ("integrate_spectrum", {"source": "sk", "flavor": "nue", "e_min_gev": 2000.0,
                            "e_max_gev": 3000.0, "weighting": "flux"}, "No Super-K nue bin"),
])
def test_cross_field_errors_explain_the_fix(name, args, message):
    """Each field is valid on its own; the combination is not. The model reads the reason."""
    with pytest.raises(ToolError, match=message) as info:
        call(name, args)
    assert "UnexpectedToolError" not in type(info.value).__name__


def test_stdio_round_trip():
    """Launch the real server as a subprocess, as the agent client will."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "atmflux.mcp_server"],
                                   cwd=str(PROJECT), env={"PYTHONPATH": str(PROJECT / "src")})

    async def session():
        async with Client(params) as client:
            tools = await client.list_tools()
            ok = await client.call_tool("get_sk_spectrum", {"flavor": "numu"})
            bad = await client.call_tool("get_honda_flux",
                                         {"flavor": "nue", "cosz_min": 1, "cosz_max": 0})
            return tools, ok, bad

    tools, ok, bad = asyncio.run(session())
    assert len(tools.tools) == 3
    assert not ok.is_error and json.loads(ok.content[0].text)["n_bins"] == 12
    assert bad.is_error and "must be smaller" in bad.content[0].text
