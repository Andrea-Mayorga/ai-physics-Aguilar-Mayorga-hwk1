"""atmflux-mcp: read-only MCP server that gives the agent (layer A) the *ingredients* of R.

Design (week 7): the tools return spectra and integrals; NO tool computes the double
ratio R and NO tool returns a published value (layer P). The agent must sum nu + nubar
for Honda, choose the energy range and weighting, form the ratios, propagate the errors
and do the arithmetic itself. That composition is what the project evaluates.

Tools, each a thin wrapper around the same functions layer C uses:
  - get_sk_spectrum(flavor)                      -> sk_data.read_sk_table
  - get_honda_flux(flavor, cosz_min, cosz_max)   -> honda.read_honda (+ zenith average)
  - integrate_spectrum(source, flavor, e_min_gev, e_max_gev, weighting)
                                                 -> double_ratio.integrate
A bug in that shared code would affect C and A equally (common mode); the C-vs-P check
and the pytest suite guard against it.

The server reads only the committed files in data/ (verified against their SHA-256 at
start-up), makes no network calls, and uses stdio transport.

Counterfactual mode (part 2, memory-vs-computation test): if the environment variable
ATMFLUX_SK_NUMU_SCALE is set (e.g. 0.6), the Super-K nu_mu spectrum and its absolute errors
are multiplied by that factor before they are served, so every R computed from the tools is
scaled by the same factor. Nothing in the tool output says so: an agent that computes R from
the data tracks the change; an agent that answers from memory does not.

Usage, from the atm_nu_double_ratio folder:
    PYTHONPATH=src python -m atmflux.mcp_server --test   # call every tool once, no LLM
    PYTHONPATH=src python -m atmflux.mcp_server          # serve over stdio (the agent
                                                         # client launches this itself)
"""

import asyncio
import json
import os
import sys
from functools import lru_cache
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .compare import to_sk_bins
from .double_ratio import integrate
from .honda import COLUMNS, read_honda
from .reproduce import PROJECT, verify_inputs
from .sk_data import read_sk_table

SERVER_VERSION = "1.0.0"
DATA = PROJECT / "data"
SK_FILES = {"numu": "sk_numu_flux.csv", "nue": "sk_nue_flux.csv"}
HONDA_FILE = "honda2014_kamioka_cosz20_solmin.d.gz"
# Honda flavour -> the Super-K table whose bins it is integrated in (same family)
FAMILY = {"numu": "numu", "numubar": "numu", "nue": "nue", "nuebar": "nue"}
SK_UNITS = "GeV cm^-2 s^-1 sr^-1"
HONDA_UNITS = "(m^2 s sr GeV)^-1"
INTEGRAL_UNITS = {"flux": "cm^-2 s^-1 sr^-1", "sigma": "GeV cm^-2 s^-1 sr^-1"}

server = MCPServer(
    "atmflux-mcp",
    version=SERVER_VERSION,
    instructions=(
        "Read-only access to two public atmospheric-neutrino data sets: the Super-Kamiokande "
        "unfolded energy spectra (Richard et al., PRD 94, 052001 (2016), HEPData ins1401192) "
        "and the HKKM2014 flux prediction for Kamioka at solar minimum (Honda et al., "
        "PRD 92, 023004 (2015)). The tools return data and integrals only; any further "
        "calculation is up to you."
    ),
)


COUNTERFACTUAL_ENV = "ATMFLUX_SK_NUMU_SCALE"


def numu_scale():
    """Hidden counterfactual factor on the Super-K nu_mu spectrum (1.0 = real data)."""
    return float(os.environ.get(COUNTERFACTUAL_ENV, "1.0"))


@lru_cache(maxsize=1)
def _inputs():
    """Load the three inputs once, after checking their SHA-256 (raises on mismatch)."""
    verify_inputs(DATA)
    sk = {f: read_sk_table(DATA / name) for f, name in SK_FILES.items()}
    scale = numu_scale()
    if scale != 1.0:  # counterfactual: same relative errors, nu_mu flux scaled
        sk["numu"] = dict(sk["numu"], e2phi=sk["numu"]["e2phi"] * scale,
                          err=sk["numu"]["err"] * scale)
    energies, blocks = read_honda(DATA / HONDA_FILE)
    return sk, energies, blocks


def _zenith_average(blocks, flavor, cosz_min, cosz_max):
    """Flux of one flavour averaged over cos(theta) in [cosz_min, cosz_max].

    Each Honda block counts with the width of its overlap with the interval (solid angle
    is proportional to the width in cos(theta)). Over [-1, 1] this equals
    honda.angle_average(blocks, [flavor]).
    """
    total, width = 0.0, 0.0
    for c1, c2, table in blocks:
        lo, hi = min(c1, c2), max(c1, c2)
        overlap = min(hi, cosz_max) - max(lo, cosz_min)
        if overlap > 0:
            total = total + table[:, COLUMNS[flavor]] * overlap
            width += overlap
    return total / width


def _range_used(table, e_min, e_max):
    """Energy range (GeV) actually covered by the bins after clipping to [e_min, e_max]."""
    lo_cut, hi_cut = np.log10(e_min), np.log10(e_max)
    pieces = [(max(lo, lo_cut), min(hi, hi_cut)) for lo, hi in zip(table["lo"], table["hi"])
              if min(hi, hi_cut) > max(lo, lo_cut)]
    if not pieces:
        return None, 0
    return [round(10 ** pieces[0][0], 4), round(10 ** pieces[-1][1], 4)], len(pieces)


@server.tool()
def get_sk_spectrum(
    flavor: Annotated[Literal["numu", "nue"], Field(
        description="'numu' for nu_mu + anti-nu_mu, 'nue' for nu_e + anti-nu_e. Super-K "
                    "publishes neutrinos and antineutrinos combined, so there is no "
                    "separate antineutrino spectrum.")],
) -> dict:
    """Super-Kamiokande unfolded energy spectrum of one flavour, bins exactly as published.

    Returns the bin edges and centres in log10(E/GeV), E^2*Phi per bin (nu + anti-nu,
    averaged over all directions) and the total (statistical + systematic) error in percent.
    """
    sk, _, _ = _inputs()
    t = sk[flavor]
    return {
        "dataset": "Super-Kamiokande I-IV unfolded spectrum, HEPData ins1401192",
        "flavor": f"{flavor} + {flavor}bar (combined)",
        "log10_E_GeV_center": t["logE"].tolist(),
        "log10_E_GeV_low": t["lo"].tolist(),
        "log10_E_GeV_high": t["hi"].tolist(),
        "E2_phi": t["e2phi"].tolist(),
        "E2_phi_units": SK_UNITS,
        "error_percent": np.round(100 * t["err"] / t["e2phi"], 6).tolist(),
        "n_bins": len(t["e2phi"]),
    }


@server.tool()
def get_honda_flux(
    flavor: Annotated[Literal["numu", "numubar", "nue", "nuebar"], Field(
        description="One flavour per call: 'numu', 'numubar', 'nue' or 'nuebar'.")],
    cosz_min: Annotated[float, Field(ge=-1, le=1, description=(
        "Lower limit of cos(zenith); -1 = upward-going (crossed the Earth).")) ] = -1.0,
    cosz_max: Annotated[float, Field(ge=-1, le=1, description=(
        "Upper limit of cos(zenith); +1 = downward-going.")) ] = 1.0,
) -> dict:
    """HKKM2014 predicted flux Phi(E) at Kamioka (solar minimum) for ONE flavour.

    The flux is averaged over cos(zenith) in [cosz_min, cosz_max] (default: all directions)
    and given on Honda's grid of 101 energies. Units are Honda's: per m^2, and Phi
    (not E^2*Phi). No oscillation is applied.
    """
    if cosz_min >= cosz_max:
        raise ToolError(f"cosz_min ({cosz_min}) must be smaller than cosz_max ({cosz_max}).")
    _, energies, blocks = _inputs()
    phi = _zenith_average(blocks, flavor, cosz_min, cosz_max)
    return {
        "dataset": "HKKM2014, Kamioka, azimuth-averaged, solar minimum",
        "flavor": flavor,
        "cosz_range": [cosz_min, cosz_max],
        "E_GeV": energies.tolist(),
        "phi": phi.tolist(),
        "phi_units": HONDA_UNITS,
        "n_points": len(energies),
    }


@server.tool()
def integrate_spectrum(
    source: Annotated[Literal["sk", "honda"], Field(
        description="'sk' = Super-Kamiokande measured spectrum; 'honda' = HKKM2014 "
                    "prediction, averaged over all directions.")],
    flavor: Annotated[Literal["numu", "numubar", "nue", "nuebar"], Field(
        description="For 'sk' only 'numu' or 'nue' (nu + anti-nu combined). For 'honda' one "
                    "flavour per call: neutrinos and antineutrinos are separate.")],
    e_min_gev: Annotated[float, Field(gt=0, description="Lower neutrino energy limit, GeV.")],
    e_max_gev: Annotated[float, Field(gt=0, description="Upper neutrino energy limit, GeV.")],
    weighting: Annotated[Literal["flux", "sigma"], Field(
        description="'flux': integral of Phi(E) dE (counts neutrinos). 'sigma': integral of "
                    "Phi(E) * E dE (each neutrino weighted by a cross section proportional "
                    "to E).")],
) -> dict:
    """Integrate one spectrum over [e_min_gev, e_max_gev] in the Super-Kamiokande bins.

    E^2*Phi is taken as constant within each Super-K bin; bins that cross a limit are
    clipped, and 'range_used_gev' reports the range actually covered. The Honda flux is
    first averaged inside the Super-K bins of the same flavour family, so both sources are
    integrated identically. For 'sk' the error is given two ways, because Super-K does not
    publish bin-to-bin correlations: errors uncorrelated (summed in quadrature) and fully
    correlated (summed linearly). Honda's prediction carries no error here.
    """
    if source == "sk" and flavor not in SK_FILES:
        raise ToolError(f"Super-K publishes nu + anti-nu combined: use flavor 'numu' or 'nue' "
                         f"with source 'sk', not '{flavor}'.")
    if e_min_gev >= e_max_gev:
        raise ToolError(f"e_min_gev ({e_min_gev}) must be smaller than e_max_gev ({e_max_gev}).")
    sk, energies, blocks = _inputs()
    table = sk[FAMILY[flavor]]
    used, n_bins = _range_used(table, e_min_gev, e_max_gev)
    if used is None:
        lo, hi = 10 ** table["lo"][0], 10 ** table["hi"][-1]
        raise ToolError(f"No Super-K {FAMILY[flavor]} bin overlaps [{e_min_gev}, {e_max_gev}] "
                         f"GeV; the bins cover {lo:.3g}-{hi:.3g} GeV.")
    result = {"source": source, "flavor": flavor, "weighting": weighting,
              "requested_range_gev": [e_min_gev, e_max_gev], "range_used_gev": used,
              "n_bins_used": n_bins, "units": INTEGRAL_UNITS[weighting]}
    if source == "sk":
        value, _, err_none = integrate(table, table["e2phi"], e_min_gev, e_max_gev,
                                       weighting, "none")
        _, _, err_full = integrate(table, table["e2phi"], e_min_gev, e_max_gev,
                                   weighting, "full")
        result.update(integral=float(value), error_uncorrelated=float(err_none),
                      error_fully_correlated=float(err_full))
    else:
        phi = _zenith_average(blocks, flavor, -1.0, 1.0)
        predicted = to_sk_bins(energies, phi, table)
        _, value, _ = integrate(table, predicted, e_min_gev, e_max_gev, weighting, "none")
        result.update(integral=float(value), error=None)
    return result


def _smoke_test():
    """Call every tool once and print a short summary (no LLM, no network)."""
    print("get_sk_spectrum(numu):", get_sk_spectrum("numu")["n_bins"], "bins")
    print("get_honda_flux(numubar):", get_honda_flux("numubar")["n_points"], "energies")
    for source, flavor in [("sk", "numu"), ("honda", "numu"), ("honda", "numubar")]:
        r = integrate_spectrum(source, flavor, 0.1, 1.33, "sigma")
        print(f"integrate_spectrum({source}, {flavor}, 0.1-1.33 GeV, sigma):",
              json.dumps({k: r[k] for k in ("integral", "range_used_gev", "units")}))


if __name__ == "__main__":
    if "--test" in sys.argv:
        _smoke_test()
    else:
        asyncio.run(server.run_stdio_async())
