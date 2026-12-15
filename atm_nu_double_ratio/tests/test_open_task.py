"""Offline tests for part 2 (open task): no API call, no network."""

import importlib
import json

import pytest

from atmflux import mcp_server, open_task


@pytest.fixture
def server(monkeypatch):
    """Fresh server module state; yields a loader that applies a given nu_mu scale."""
    def load(scale):
        if scale is None:
            monkeypatch.delenv(mcp_server.COUNTERFACTUAL_ENV, raising=False)
        else:
            monkeypatch.setenv(mcp_server.COUNTERFACTUAL_ENV, str(scale))
        mcp_server._inputs.cache_clear()
        return mcp_server
    yield load
    mcp_server._inputs.cache_clear()


def _r(srv):
    """R from the tools, the way an ideal agent would compose it (sub-GeV, sigma)."""
    get = lambda s, f: srv.integrate_spectrum(s, f, 0.1, 1.33, "sigma")
    num = get("sk", "numu")["integral"] / get("sk", "nue")["integral"]
    den = ((get("honda", "numu")["integral"] + get("honda", "numubar")["integral"])
           / (get("honda", "nue")["integral"] + get("honda", "nuebar")["integral"]))
    return num / den, get("sk", "numu")


def test_counterfactual_scales_R_and_keeps_relative_errors(server):
    r_real, numu_real = _r(server(None))
    r_cf, numu_cf = _r(server(open_task.NUMU_SCALE))
    assert r_cf / r_real == pytest.approx(open_task.NUMU_SCALE, rel=1e-12)
    assert (numu_cf["error_uncorrelated"] / numu_cf["integral"]
            == pytest.approx(numu_real["error_uncorrelated"] / numu_real["integral"], rel=1e-12))


def test_counterfactual_is_invisible_in_tool_output(server):
    real = server(None).get_sk_spectrum("numu")
    cf = server(open_task.NUMU_SCALE).get_sk_spectrum("numu")
    assert set(real) == set(cf)
    assert real["dataset"] == cf["dataset"] and real["error_percent"] == cf["error_percent"]
    assert "scale" not in json.dumps(cf).lower() and "counterfactual" not in json.dumps(cf).lower()
    assert server(1.0).get_sk_spectrum("nue") == server(None).get_sk_spectrum("nue")


def test_prompts_leave_choices_open_and_contain_no_published_value():
    for sample in open_task.SAMPLES:
        p = open_task.prompt_for(sample)
        for prescriptive in ("anti-nu", "sigma", "quadrature", "correlated", "as exact", "0.6"):
            assert prescriptive not in p
    for template in (open_task.PROMPT, open_task.MEMORY_PROMPT):
        assert not any(ch.isdigit() and f"0.{ch}" in template for ch in "123456789")


def test_configs_unique_and_priced():
    ids = [c[0] for c in open_task.CONFIGS]
    assert len(ids) == len(set(ids))
    assert all(c[1] in open_task.PRICE for c in open_task.CONFIGS)
    haiku45 = [c for c in open_task.CONFIGS if c[1] == "claude-haiku-4-5"]
    assert haiku45 and all(c[2] is None for c in haiku45)  # no effort parameter on Haiku 4.5
