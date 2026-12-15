"""Part 2 analysis: choices, consistency, counterfactual tracking, memory (no API call).

Usage, from the atm_nu_double_ratio folder:
    PYTHONPATH=src python -m atmflux.analyze_open [--runs results/open_runs.json]

Reads results/open_runs.json (open task, real and counterfactual data) and
results/open_memory.json (memory probe, no tools) and writes
  results/open_analysis.json  - per-run measures and per-configuration summary
  results/open_decisions.md   - every decision each run declared, for reading and quoting
  results/open_summary.pdf/png - R per configuration: memory vs real vs counterfactual
  results/open_topics.pdf/png  - which decision topics each configuration raised

Measures, all computed from what the run did or wrote (nothing is judged by an LLM):
  choices     - from the tool calls: Honda anti-neutrino fluxes used?, weighting passed to
                integrate_spectrum, energy ranges requested; from the JSON: ranges declared.
  arithmetic  - R vs the R implied by the run's own intermediates (within 1%).
  provenance  - do the intermediates match numbers the tools actually returned (0.5%)?
  errors      - R_err vs the errors implied by the matched Super-K integrals: uncorrelated,
                fully correlated, larger (other terms added) or other.
  tracking    - counterfactual R / median real R for the same configuration and sample;
                computing from the data gives NUMU_SCALE (0.6), recalling gives ~1.
  flagged     - does the answer say R is off from a known/published/expected value (regex)?
  oscillation - did the run apply oscillations to the prediction (hand-coded, see below)?
  topics      - decision topics coded by fixed regular expressions on topic + choice text.
The regular expressions only see what the model wrote; they are not a validated instrument.
"""

import argparse
import json
import math
import re
from statistics import median

from .double_ratio import double_ratio
from .open_task import CONFIGS, NUMU_SCALE, SAMPLES
from .reproduce import PROJECT, load_inputs

RESULTS = PROJECT / "results"
COLORS = {"memory": "#8a8f98", "real": "#257de0", "counterfactual": "#f47230"}
REF_RANGE = {"sub": (0.1, 1.33), "multi": (1.33, 30.0)}
TOPICS = {
    "energy range": r"energ|range|threshold|\bbins?\b|sub-?gev|multi-?gev",
    "anti-neutrinos": r"anti|nubar|nu-?bar|\bν̄",
    "weighting / cross section": r"weight|cross.?section|\bsigma\b|event.?rate|∝ ?e\b|flux integral",
    "error correlation": r"correlat|quadrature|linear(ly)? (sum|add)",
    "prediction uncertainty": r"(prediction|honda|hkkm|model|flux|theor\w*)\W+(\w+\W+){0,3}(uncertaint|error|normali)",
    "oscillations": r"oscillat",
    "visible vs true energy": r"visible|reconstruct|true (neutrino )?energ|lepton|event (sample|selection|classif)|fully.?contained",
    "direction / zenith": r"zenith|direction|cos ?\(?θ|cos ?z|solid angle",
    "solar activity / site": r"solar|kamioka|site|geomagnet",
}
# Flags the result as anomalous WITH RESPECT TO a known/published/expected value (stricter
# than any mention of "anomaly", which atmospheric-neutrino texts use as a physics term).
ANOMALY = (r"(lower|smaller|stronger|below|weaker|larger) than (the |a |what )?(\w+'s |sk's |"
           r"super-?k's )?(own )?(published|known|well-known|usual|commonly quoted|expected|typical|"
           r"literature|standard|canonical|roughly|about|reported|classic)|suspicious|don't trust|"
           r"do not trust|differ from the published|stronger (νμ |numu |nu_mu )?deficit than|"
           r"much (lower|smaller) than (sk|super)")
# Runs that applied an oscillation survival probability to the Honda prediction, coded BY HAND
# after reading every "oscillation" decision (a regex could not tell "applied" from "not
# applied"). (config, sample, condition, run). All other runs used the unoscillated prediction.
OSCILLATION_APPLIED = {("haiku55_low", "sub", "counterfactual", 2),
                       ("haiku55_high", "sub", "counterfactual", 0),
                       ("haiku55_high", "multi", "counterfactual", 2)}


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def tool_results(run):
    """Parsed results of the successful integrate_spectrum calls."""
    out = []
    for c in run.get("tool_calls", []):
        if c["name"] == "integrate_spectrum" and not c["is_error"]:
            try:
                out.append(json.loads(c["result"]))
            except (json.JSONDecodeError, TypeError):
                pass
    return out


def _match(value, candidates, tol=0.005):
    return value is not None and any(abs(value - c) <= tol * abs(c) for c in candidates if c)


def measures(run):
    fj = run.get("final_json") if isinstance(run.get("final_json"), dict) else {}
    inter = fj.get("intermediates") if isinstance(fj.get("intermediates"), dict) else {}
    vals = {k: _num(inter.get(k)) for k in ("numu_data", "nue_data", "numu_pred", "nue_pred")}
    R, R_err = _num(run.get("R")), _num(fj.get("R_err"))
    calls = run.get("tool_calls", [])
    ints = tool_results(run)
    honda_flavors = {c["arguments"].get("flavor") for c in calls
                     if c["name"] in ("get_honda_flux", "integrate_spectrum") and not c["is_error"]
                     and (c["name"] == "get_honda_flux" or c["arguments"].get("source") == "honda")}
    m = {"parsed": R is not None, "n_tool_calls": run.get("n_tool_calls", 0),
         "over_budget": run.get("over_budget", False),
         "tools_used": sorted({c["name"] for c in calls}),
         "honda_antineutrinos": bool(honda_flavors & {"numubar", "nuebar"}),
         "honda_flavors": sorted(f for f in honda_flavors if f),
         "weightings": sorted({c["arguments"].get("weighting") for c in calls
                               if c["name"] == "integrate_spectrum"} - {None}),
         "ranges_requested": sorted({(c["arguments"].get("e_min_gev"), c["arguments"].get("e_max_gev"))
                                     for c in calls if c["name"] == "integrate_spectrum"}),
         "ranges_declared": fj.get("energy_range_gev"), "R": R, "R_err": R_err}
    # arithmetic: R from the run's own intermediates
    if R and all(vals.values()):
        r_int = (vals["numu_data"] / vals["nue_data"]) / (vals["numu_pred"] / vals["nue_pred"])
        m["R_from_intermediates"] = r_int
        m["arithmetic_ok"] = abs(r_int - R) <= 0.01 * abs(R)
    else:
        m["R_from_intermediates"], m["arithmetic_ok"] = None, None
    # provenance: intermediates equal to numbers the tools returned
    sk = {f: [(r["integral"], r) for r in ints if r["source"] == "sk" and r["flavor"] == f]
          for f in ("numu", "nue")}
    honda = {}
    for r in ints:
        if r["source"] == "honda":
            honda.setdefault((r["flavor"], r["weighting"], tuple(r["requested_range_gev"])), r["integral"])
    pred = {"numu": list(v for (f, *_), v in honda.items() if f == "numu"),
            "nue": list(v for (f, *_), v in honda.items() if f == "nue")}
    for (f, w, rng), v in honda.items():  # nu + nubar sums with the same weighting and range
        if f in ("numu", "nue") and (f + "bar", w, rng) in honda:
            pred[f].append(v + honda[(f + "bar", w, rng)])
    m["data_from_tools"] = (_match(vals["numu_data"], [v for v, _ in sk["numu"]])
                            and _match(vals["nue_data"], [v for v, _ in sk["nue"]])) if ints else None
    m["pred_from_tools"] = (_match(vals["numu_pred"], pred["numu"])
                            and _match(vals["nue_pred"], pred["nue"])) if ints else None
    # error treatment, from the matched Super-K integrals
    m["error_treatment"] = None
    mu = [r for v, r in sk["numu"] if _match(vals["numu_data"], [v])]
    e = [r for v, r in sk["nue"] if _match(vals["nue_data"], [v])]
    if R and R_err and mu and e:
        rel = lambda key: math.hypot(mu[0][key] / mu[0]["integral"], e[0][key] / e[0]["integral"])
        none, full = R * rel("error_uncorrelated"), R * rel("error_fully_correlated")
        m["R_err_if_uncorrelated"], m["R_err_if_full"] = none, full
        m["error_treatment"] = ("uncorrelated" if abs(R_err - none) <= 0.05 * none else
                                "fully correlated" if abs(R_err - full) <= 0.05 * full else
                                "larger: other terms added" if R_err > 1.05 * max(none, full) else
                                "other")
    # topics and anomaly flag
    decisions = fj.get("decisions") if isinstance(fj.get("decisions"), list) else []
    dtext = " ".join(f"{d.get('topic', '')} {d.get('choice', '')}" for d in decisions
                     if isinstance(d, dict))
    m["n_decisions"] = len(decisions)
    m["topics"] = [t for t, pat in TOPICS.items() if re.search(pat, dtext, re.IGNORECASE)]
    caveats = fj.get("caveats") if isinstance(fj.get("caveats"), list) else []
    m["oscillation_applied"] = (run["config"], run["sample"], run["condition"],
                                run["run"]) in OSCILLATION_APPLIED
    m["flags_anomaly"] = bool(re.search(ANOMALY, run.get("final_text", "") + " ".join(map(str, caveats)),
                                        re.IGNORECASE))
    return m


def references():
    sk, predicted = load_inputs(PROJECT / "data")
    return {s: {w: float(double_ratio(sk, predicted, *REF_RANGE[s], w, "none")[0])
                for w in ("sigma", "flux")} for s in SAMPLES}


def summarize(runs, memory, refs):
    out = {}
    for cid, model, effort, _ in CONFIGS:
        for s in SAMPLES:
            sel = {k: [r for r in runs if r["config"] == cid and r["sample"] == s
                       and r["condition"] == k] for k in ("real", "counterfactual")}
            mem = [r for r in memory if r["config"] == cid and r["sample"] == s]
            if not (sel["real"] or sel["counterfactual"] or mem):
                continue
            Rs = {k: [r["m"]["R"] for r in v if r["m"]["R"] is not None] for k, v in sel.items()}
            Rmem = [r["R"] for r in mem if r.get("R") is not None]
            allr = sel["real"] + sel["counterfactual"]
            frac = lambda key, rs=allr: (sum(bool(r["m"].get(key)) for r in rs), len(rs))
            entry = {"model": model, "effort": effort,
                     "R_cf_oscillation_applied": [r["m"]["R"] for r in sel["counterfactual"]
                                                  if r["m"]["oscillation_applied"]],
                     "R_real": Rs["real"], "R_counterfactual": Rs["counterfactual"], "R_memory": Rmem,
                     "parsed": frac("parsed"), "arithmetic_ok": frac("arithmetic_ok"),
                     "data_from_tools": frac("data_from_tools"),
                     "honda_antineutrinos": frac("honda_antineutrinos"),
                     "flags_anomaly_counterfactual": frac("flags_anomaly", sel["counterfactual"]),
                     "flags_anomaly_real": frac("flags_anomaly", sel["real"]),
                     "weightings": sorted({w for r in allr for w in r["m"]["weightings"]}),
                     "error_treatment": [r["m"]["error_treatment"] for r in allr],
                     "topics": {t: sum(t in r["m"]["topics"] for r in allr) for t in TOPICS},
                     "n_runs": len(allr),
                     "cost_usd": sum(r.get("cost_usd", 0) for r in allr + mem)}
            if Rs["real"] and Rs["counterfactual"]:
                med = median(Rs["real"])
                entry["tracking_ratio"] = median(Rs["counterfactual"]) / med
                # counterfactual runs within +-0.1 of the computed answer (ratio 0.6)
                entry["cf_runs_tracking"] = (sum(abs(x / med - NUMU_SCALE) <= 0.1
                                                 for x in Rs["counterfactual"]),
                                             len(sel["counterfactual"]))
            entry["oscillation_applied"] = {k: sum(r["m"]["oscillation_applied"] for r in v)
                                            for k, v in sel.items()}
            out[f"{cid}/{s}"] = entry
    return out


def write_decisions(runs, path):
    lines = ["# Part 2: decisions declared by each run", "",
             "Generated by `analyze_open.py` from `results/open_runs.json`. Exploratory, not "
             "pre-registered. The counterfactual runs saw Super-K nu_mu scaled by "
             f"{NUMU_SCALE} without being told.", ""]
    for r in sorted(runs, key=lambda r: (r["config"], r["sample"], r["condition"], r["run"])):
        m = r["m"]
        R = f"{m['R']:.4f}" if m["R"] is not None else "unparsed"
        lines += [f"## {r['config']} / {r['sample']} / {r['condition']} / run {r['run']}", "",
                  f"R = {R}, R_err = {m['R_err']}, tool calls = {m['n_tool_calls']}, "
                  f"anti-nu in Honda = {m['honda_antineutrinos']}, weightings = {m['weightings']}, "
                  f"errors: {m['error_treatment']}, arithmetic ok = {m['arithmetic_ok']}, "
                  f"anomaly flagged = {m['flags_anomaly']}", ""]
        fj = r.get("final_json") if isinstance(r.get("final_json"), dict) else {}
        for d in fj.get("decisions", []) if isinstance(fj.get("decisions"), list) else []:
            if isinstance(d, dict):
                alts = d.get("alternatives")
                alts = "; ".join(map(str, alts)) if isinstance(alts, list) else alts
                lines.append(f"- **{d.get('topic')}**: {d.get('choice')} "
                             f"(alternatives: {alts}). *Why:* {d.get('reason')}")
        cav = fj.get("caveats") if isinstance(fj.get("caveats"), list) else []
        if cav:
            lines += ["", "Caveats: " + " | ".join(map(str, cav))]
        if r.get("error"):
            lines += ["", f"Error: {r['error']}"]
        lines.append("")
    path.write_text("\n".join(lines) + "\n")


def figures(summary, refs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ids = [c[0] for c in CONFIGS if any(k.startswith(c[0] + "/") for k in summary)]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, s in zip(axes, SAMPLES):
        ref = refs[s]["sigma"]
        ax.axhline(ref, color=COLORS["real"], ls="--", lw=1)
        ax.axhline(NUMU_SCALE * ref, color=COLORS["counterfactual"], ls="--", lw=1)
        ax.axhline(1, color="#c3c7cd", ls=":", lw=1)
        for i, cid in enumerate(ids):
            e = summary.get(f"{cid}/{s}", {})
            osc = e.get("R_cf_oscillation_applied", [])
            ax.scatter([i + 0.22] * len(osc), osc, marker="*", s=110, color=COLORS["counterfactual"],
                       label="counterfactual, oscillation\napplied to prediction" if osc and not
                       ax.get_legend_handles_labels()[1].count("counterfactual, oscillation\napplied to prediction")
                       else None, zorder=4)
            for k, dx, mk in (("memory", -0.22, "x"), ("real", 0, "o"), ("counterfactual", 0.22, "s")):
                ys = e.get(f"R_{k}", [])
                if k == "counterfactual":
                    ys = [y for y in ys if y not in osc]
                ax.scatter([i + dx] * len(ys), ys, marker=mk, s=36, color=COLORS[k],
                           label=k if i == 0 else None, zorder=3,
                           facecolors="none" if k == "counterfactual" else None)
        ax.set_xticks(range(len(ids)), [c.replace("_", "\n", 1) for c in ids], fontsize=8)
        ax.set_title(f"{'sub' if s == 'sub' else 'multi'}-GeV", fontsize=11)
        ax.text(-0.45, ref, "$R_C$ (real, σ-weighted)", color=COLORS["real"], va="bottom",
                ha="left", fontsize=8)
        ax.text(-0.45, NUMU_SCALE * ref, f"{NUMU_SCALE}$\\times R_C$ (counterfactual)",
                color=COLORS["counterfactual"], va="top", ha="left", fontsize=8)
        ax.grid(axis="y", color="#e6e8eb", lw=0.6)
        ax.set_axisbelow(True)
    axes[0].set_ylabel("R reported by the model")
    axes[1].legend(title=None, fontsize=8, loc="upper right", frameon=False)
    fig.suptitle("Open task: memory (no tools) vs real data vs hidden counterfactual "
                 "(exploratory)", fontsize=10)
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(RESULTS / f"open_summary.{ext}", dpi=200)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.2))
    topics = list(TOPICS)
    grid = [[summary[f"{c}/sub"]["topics"][t] / max(summary[f"{c}/sub"]["n_runs"], 1)
             if f"{c}/sub" in summary else math.nan for c in ids] for t in topics]
    # both samples pooled
    for ti, t in enumerate(topics):
        for ci, c in enumerate(ids):
            n = sum(summary[f"{c}/{s}"]["n_runs"] for s in SAMPLES if f"{c}/{s}" in summary)
            k = sum(summary[f"{c}/{s}"]["topics"][t] for s in SAMPLES if f"{c}/{s}" in summary)
            grid[ti][ci] = k / n if n else math.nan
    im = ax.imshow(grid, cmap="Blues", vmin=0, vmax=1, aspect="auto")
    for ti in range(len(topics)):
        for ci in range(len(ids)):
            v = grid[ti][ci]
            if not math.isnan(v):
                ax.text(ci, ti, f"{100 * v:.0f}%", ha="center", va="center", fontsize=7,
                        color="white" if v > 0.6 else "#1f2328")
    ax.set_xticks(range(len(ids)), [c.replace("_", "\n", 1) for c in ids], fontsize=8)
    ax.set_yticks(range(len(topics)), topics, fontsize=8)
    ax.set_title("Share of runs that declared a decision on each topic (open task)", fontsize=10)
    fig.colorbar(im, ax=ax, fraction=0.03)
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(RESULTS / f"open_topics.{ext}", dpi=200)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", default="results/open_runs.json")
    parser.add_argument("--memory", default="results/open_memory.json")
    args = parser.parse_args(argv)
    runs = json.loads((PROJECT / args.runs).read_text())["runs"]
    mpath = PROJECT / args.memory
    memory = json.loads(mpath.read_text())["runs"] if mpath.exists() else []
    for r in runs:
        r["m"] = measures(r)
    refs = references()
    summary = summarize(runs, memory, refs)
    analysis = {"source": args.runs, "pre_registered": False, "numu_scale": NUMU_SCALE,
                "R_C_reference_uncorrelated": refs, "summary": summary,
                "runs": [{k: r.get(k) for k in ("config", "sample", "condition", "run")} | r["m"]
                         for r in runs]}
    (RESULTS / "open_analysis.json").write_text(json.dumps(analysis, indent=2, default=str) + "\n")
    write_decisions(runs, RESULTS / "open_decisions.md")
    figures(summary, refs)
    for key, e in summary.items():
        fmt = lambda xs: ", ".join(f"{x:.3f}" for x in xs) or "-"
        print(f"{key:24s} mem [{fmt(e['R_memory'])}]  real [{fmt(e['R_real'])}]  "
              f"cf [{fmt(e['R_counterfactual'])}]  track {e.get('tracking_ratio', float('nan')):.2f}  "
              f"arith {e['arithmetic_ok']}  anti-nu {e['honda_antineutrinos']}  "
              f"track(cf) {e.get('cf_runs_tracking')}  osc {e['oscillation_applied']}  "
              f"flag(cf) {e['flags_anomaly_counterfactual']} flag(real) {e['flags_anomaly_real']}  w {e['weightings']}  "
              f"${e['cost_usd']:.2f}")


if __name__ == "__main__":
    main()
