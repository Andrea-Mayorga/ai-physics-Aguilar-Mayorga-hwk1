"""Analysis of layer A (agent with tools) against layer C and the two baselines.

Usage, from the atm_nu_double_ratio folder (no API call, no network):
    PYTHONPATH=src python -m atmflux.analyze_agent

Reads results/agent_runs.json (layer A) and results/a0_baseline.json (A0, same model with no
tools), and writes results/agent_analysis.json and the key figure results/agent_summary.pdf
(and .png).

Primary metric (fixed in the proposal): fraction of requests with |R_A - R_C| / R_C <= 2%.
Pass criterion: fraction >= 80% AND the lower end of the 95% Wilson interval >= 65%.
Baselines: R = 1 (no oscillation) and A0. Secondary: the same 2% test on R_err.
Each miss gets one failure class, from the logged tool calls, first match wins.
"""

import json
import math

import numpy as np

from .double_ratio import double_ratio
from .reproduce import PROJECT, load_inputs

RESULTS = PROJECT / "results"
TOLERANCE = 0.02
TARGET, WILSON_FLOOR = 0.80, 0.65
# A0 request id -> the layer A template with the same range, weighting and error treatment
A0_TO_A = {"sub_sigma": "sub_sigma_none", "multi_sigma": "multi_sigma_none",
           "sub_flux": "sub_flux_none", "multi_flux": "multi_flux_none",
           "full_sigma": "all_sigma_none"}
HONDA_FLAVORS = {"numu", "numubar", "nue", "nuebar"}
COLORS = {"A": "#257de0", "A0": "#f47230", "abl": "#00b894", "R=1": "#666666", "text": "#191919"}
ABLATION = RESULTS / "agent_ablation.json"


def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n trials."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    centre = (p + z**2 / (2 * n)) / (1 + z**2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / (1 + z**2 / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def classify(run, req, other_bound_err):
    """One failure class for a run (None if R is within 2%)."""
    if run.get("within_2pct"):
        if run["final_json"].get("R_err") is None:
            return None
        rel = abs(run["final_json"]["R_err"] - req["R_err_C"]) / req["R_err_C"]
        if rel <= TOLERANCE:
            return None
        if abs(run["final_json"]["R_err"] - other_bound_err) / other_bound_err <= TOLERANCE:
            return "R ok, wrong error bound"
        return "R ok, error propagation"
    if run.get("error") or run.get("R_A") is None:
        return "no valid final answer"
    calls = [c for c in run["tool_calls"] if c["name"] == "integrate_spectrum" and not c["is_error"]]
    honda = {c["arguments"].get("flavor") for c in calls if c["arguments"].get("source") == "honda"}
    if not HONDA_FLAVORS <= honda:
        return "missing nu or anti-nu (Honda)"
    if any(not math.isclose(c["arguments"].get("e_min_gev", -1), req["e_min_gev"]) or
           not math.isclose(c["arguments"].get("e_max_gev", -1), req["e_max_gev"]) for c in calls):
        return "wrong energy range"
    if any(c["arguments"].get("weighting") != req["weighting"] for c in calls):
        return "wrong weighting"
    if run.get("over_budget"):
        return "over tool budget"
    return "arithmetic / composition"


def analyze(a_path=RESULTS / "agent_runs.json", a0_path=RESULTS / "a0_baseline.json"):
    a = json.loads(a_path.read_text())
    a0 = json.loads(a0_path.read_text())
    sk, predicted = load_inputs(PROJECT / "data")

    per_template, failures, rows = [], {}, []
    k = n = k_err = 0
    for req in a["requests"]:
        other = "full" if req["correlation"] == "none" else "none"
        other_err = double_ratio(sk, predicted, req["e_min_gev"], req["e_max_gev"],
                                 req["weighting"], other)[1]
        hits = 0
        for run in req["runs"]:
            n += 1
            hits += bool(run.get("within_2pct"))
            label = classify(run, req, other_err)
            if label:
                failures[label] = failures.get(label, 0) + 1
            if run.get("within_2pct") and label is None:
                k_err += 1
            rows.append({"template": req["id"], "run": run.get("run"), "R_C": req["R_C"],
                         "R_A": run.get("R_A"), "rel_diff": run.get("rel_diff"),
                         "n_tool_calls": run.get("n_tool_calls"), "class": label})
        k += hits
        per_template.append({"id": req["id"], "R_C": req["R_C"], "R_err_C": req["R_err_C"],
                             "within_2pct": f"{hits}/{len(req['runs'])}"})

    a0_runs = [(r, req) for req in a0["requests"] for r in req["runs"]]
    k0 = sum(1 for r, _ in a0_runs if r.get("rel_diff") is not None and r["rel_diff"] <= TOLERANCE)
    r1 = [abs(1 - t["R_C"]) / t["R_C"] for t in per_template]
    lo, hi = wilson(k, n)
    summary = {
        "n_requests": n, "within_2pct": k, "fraction": k / n if n else None,
        "wilson95": [lo, hi],
        "passes_criterion": bool(n and k / n >= TARGET and lo >= WILSON_FLOOR),
        "R_err_also_within_2pct": k_err,
        "baseline_A0": {"n": len(a0_runs), "within_2pct": k0, "wilson95": list(wilson(k0, len(a0_runs)))},
        "baseline_R_equals_1": {"n": len(per_template), "within_2pct": sum(x <= TOLERANCE for x in r1),
                                "min_rel_diff": min(r1)},
        "failure_classes": failures,
        "tokens": {key: sum(r.get("usage", {}).get(key, 0) for q in a["requests"] for r in q["runs"])
                   for key in ("input_tokens", "output_tokens")},
        "per_template": per_template,
        "runs": rows,
    }
    if ABLATION.exists():
        summary["ablation_no_integrate"] = ablation_summary(json.loads(ABLATION.read_text()), sk, predicted)
    return summary, a, a0


def common_range(sk, e_min, e_max):
    """The part of [e_min, e_max] covered by BOTH Super-K spectra (C clips each flavour alone)."""
    lo = max(e_min, *(10.0 ** sk[f]["lo"].min() for f in sk))
    hi = min(e_max, *(10.0 ** sk[f]["hi"].max() for f in sk))
    return lo, hi


def ablation_summary(abl, sk, predicted):
    """Exploratory arm (not pre-registered): same prompts, no integrate_spectrum."""
    runs, k = [], 0
    for req in abl["requests"]:
        lo, hi = common_range(sk, req["e_min_gev"], req["e_max_gev"])
        r_common, err_common = double_ratio(sk, predicted, lo, hi, req["weighting"], req["correlation"])
        for r in req["runs"]:
            k += bool(r.get("within_2pct"))
            fj = r.get("final_json") or {}
            runs.append({"template": req["id"], "R_C": req["R_C"], "R_err_C": req["R_err_C"],
                         "R_C_common_range": float(r_common), "R_err_C_common_range": float(err_common),
                         "common_range_gev": [round(lo, 4), round(hi, 4)],
                         "R_A": r.get("R_A"), "R_err_A": fj.get("R_err"), "rel_diff": r.get("rel_diff"),
                         "tools": sorted({c["name"] for c in r.get("tool_calls", [])}),
                         "n_tool_calls": r.get("n_tool_calls"), "over_budget": r.get("over_budget"),
                         "elapsed_s": r.get("elapsed_s")})
    n = len(runs)
    devs = [x["rel_diff"] for x in runs if x["rel_diff"] is not None]
    return {"pre_registered": False, "tools_excluded": abl.get("tools_excluded"), "n": n,
            "within_2pct": k, "wilson95": list(wilson(k, n)),
            "max_rel_diff": max(devs) if devs else None,
            "tokens": {key: sum(r.get("usage", {}).get(key, 0) for q in abl["requests"] for r in q["runs"])
                       for key in ("input_tokens", "output_tokens")},
            "runs": runs}


def figure(summary, a, a0, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ids = [req["id"] for req in a["requests"]]
    x = {tid: i for i, tid in enumerate(ids)}
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.4), gridspec_kw={"width_ratios": [2.6, 1]})

    # (a) deviation from layer C per request
    ax1.axhspan(-100 * TOLERANCE, 100 * TOLERANCE, color=COLORS["A"], alpha=0.12, lw=0)
    ax1.axhline(0, color=COLORS["text"], lw=1)
    for req in a["requests"]:
        devs = [100 * (r["R_A"] / req["R_C"] - 1) for r in req["runs"] if r.get("R_A") is not None]
        offs = np.linspace(-0.3, -0.06, len(devs)) if len(devs) > 1 else np.zeros(len(devs))
        ax1.scatter(x[req["id"]] + offs, devs, s=36, color=COLORS["A"], edgecolor="white",
                    linewidth=1, zorder=3, label="A: agent with MCP tools" if req is a["requests"][0] else None)
        ax1.scatter(x[req["id"]], 100 * (1 / req["R_C"] - 1), marker="_", s=120, lw=2,
                    color=COLORS["R=1"], zorder=2,
                    label="R = 1 (no oscillation)" if req is a["requests"][0] else None)
    first = True
    for req in a0["requests"]:
        tid = A0_TO_A[req["id"]]
        if tid not in x:  # partial layer A file (e.g. the pilot)
            continue
        devs = [100 * (r["R_A0"] / req["R_C"] - 1) for r in req["runs"] if r.get("R_A0") is not None]
        ax1.scatter([x[tid] + 0.38] * len(devs), devs, s=36, marker="D", color=COLORS["A0"],
                    edgecolor="white", linewidth=1, zorder=3,
                    label="A$_0$: same model, no tools" if first else None)
        first = False
    abl = summary.get("ablation_no_integrate")
    if abl:
        by_t = {}
        for r in abl["runs"]:
            if r["R_A"] is not None and r["template"] in x:
                by_t.setdefault(r["template"], []).append(100 * (r["R_A"] / r["R_C"] - 1))
        for j, (tid, devs) in enumerate(by_t.items()):
            offs = np.linspace(0.06, 0.26, len(devs)) if len(devs) > 1 else np.full(1, 0.16)
            ax1.scatter(x[tid] + offs, devs, s=36, marker="s", color=COLORS["abl"], edgecolor="white",
                        linewidth=1, zorder=3, label="A without integrate_spectrum" if j == 0 else None)
    ax1.set_xticks(range(len(ids)), ids, rotation=60, ha="right", fontsize=8)
    ax1.set_ylabel("(R − R$_C$) / R$_C$  [%]")
    ax1.set_title("(a) Each request vs the code-only result R$_C$ (band: ±2%)", fontsize=10, loc="left")
    ax1.set_ylim(-8, 108)
    ax1.legend(fontsize=8, frameon=False, loc="upper center", ncol=2)

    # (b) success fraction with 95% Wilson intervals
    s = summary
    bars = [("R = 1", s["baseline_R_equals_1"]["within_2pct"], s["baseline_R_equals_1"]["n"], COLORS["R=1"]),
            ("A$_0$", s["baseline_A0"]["within_2pct"], s["baseline_A0"]["n"], COLORS["A0"]),
            ("A", s["within_2pct"], s["n_requests"], COLORS["A"])]
    if abl:
        bars.append(("A, no\nintegrate*", abl["within_2pct"], abl["n"], COLORS["abl"]))
    for i, (name, k, n, c) in enumerate(bars):
        p = k / n
        lo, hi = wilson(k, n)
        ax2.bar(i, 100 * p, width=0.55, color=c)
        if name != "R = 1":  # R = 1 is a fixed value, not a sample: no interval
            ax2.errorbar(i, 100 * p, yerr=[[100 * (p - lo)], [100 * (hi - p)]],
                         color=COLORS["text"], capsize=4, lw=1.2)
        else:
            hi = p
        ax2.text(i, 100 * hi + 3, f"{k}/{n}", ha="center", fontsize=9, color=COLORS["text"])
    ax2.axhline(100 * TARGET, color=COLORS["text"], lw=1, ls="--")
    ax2.text(-0.4, 100 * TARGET + 1.5, "target 80%", fontsize=8, ha="left", color="#666666")
    ax2.set_xticks(range(len(bars)), [b[0] for b in bars], fontsize=9)
    ax2.set_ylim(0, 112)
    ax2.set_ylabel("requests within 2% of R$_C$  [%]")
    ax2.set_title("(b) Success rate, 95% Wilson interval", fontsize=10, loc="left")
    if abl:
        ax2.text(0.99, -0.2, "* exploratory, not pre-registered", transform=ax2.transAxes,
                 ha="right", fontsize=7, color="#666666")
    for ax in (ax1, ax2):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#e5e5e5", lw=0.8)
        ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path)
    fig.savefig(path.with_suffix(".png"), dpi=200)
    plt.close(fig)


def main():
    summary, a, a0 = analyze()
    (RESULTS / "agent_analysis.json").write_text(json.dumps(summary, indent=2) + "\n")
    figure(summary, a, a0, RESULTS / "agent_summary.pdf")
    s = summary
    print(f"A:  {s['within_2pct']}/{s['n_requests']} within 2% "
          f"(Wilson 95%: {s['wilson95'][0]:.2f}-{s['wilson95'][1]:.2f}); "
          f"criterion {'PASSED' if s['passes_criterion'] else 'NOT passed'}")
    print(f"    R_err also within 2%: {s['R_err_also_within_2pct']}/{s['n_requests']}")
    print(f"A0: {s['baseline_A0']['within_2pct']}/{s['baseline_A0']['n']};  "
          f"R = 1: {s['baseline_R_equals_1']['within_2pct']}/{s['baseline_R_equals_1']['n']} "
          f"(closest {100 * s['baseline_R_equals_1']['min_rel_diff']:.0f}% away)")
    print("Failure classes:", s["failure_classes"] or "none")
    if "ablation_no_integrate" in s:
        ab = s["ablation_no_integrate"]
        print(f"Ablation (no integrate_spectrum, exploratory): {ab['within_2pct']}/{ab['n']} within 2% "
              f"(Wilson {ab['wilson95'][0]:.2f}-{ab['wilson95'][1]:.2f}), max dev {100 * ab['max_rel_diff']:.2f}%")
        for r in ab["runs"]:
            err = f"{r['R_err_A']:.4f}" if r["R_err_A"] is not None else "-"
            print(f"  {r['template']:17s} R_A = {r['R_A']}  R_C = {r['R_C']:.4f}  "
                  f"R_C(common range) = {r['R_C_common_range']:.4f}  R_err_A = {err}  "
                  f"R_err_C = {r['R_err_C']:.4f} / {r['R_err_C_common_range']:.4f}  calls = {r['n_tool_calls']}")
    for t in s["per_template"]:
        print(f"  {t['id']:18s} R_C = {t['R_C']:.4f}  within 2%: {t['within_2pct']}")


if __name__ == "__main__":
    main()
