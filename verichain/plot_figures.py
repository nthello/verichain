#!/usr/bin/env python3
# plot_figures.py — VeriChain (IEEE TNSM resubmission)
# Regenerates the five Supplementary Material figures (Section S3) from the
# benchmark output of run_evaluation.py.
#
# Figures produced:
#   fig_repair.pdf/.png       interception vs repair, iterative methods
#   fig_latency.pdf/.png      latency vs success (Pareto view), all methods
#   fig_phase.pdf/.png        repair success vs designed violations k, per channel
#   fig_calibration.pdf/.png  calibrated model curves vs measured per-k rates
#   fig_scalability.pdf/.png  gate runtime and tracked-instance sweeps
#
# Data policy (first principles): every benchmark number drawn in these
# figures is recomputed from the raw per-run records in --results. There is
# deliberately NO hard-coded fallback dataset: if --results is missing or
# malformed the script exits with an error instead of drawing silently wrong
# figures. Manuscript reference values are kept in EXPECTED below and are
# used only for a printed consistency check (warning on mismatch, never a
# silent substitution).
#
# The scalability sweep is a separate measurement and is not part of the
# 40-scenario benchmark file; its values are stored in SCALABILITY_DATA and
# must coincide with manuscript Table VIII. Pass --scalability sweep.json
# to replace them with a fresh measurement.
#
# Usage:
#   python3 plot_figures.py --results results.json --outdir figs
#   python3 plot_figures.py --results results.json --scalability sweep.json

import argparse
import json
import os
import sys
from math import comb
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# ---------------------------------------------------------------------------
# IEEE figure style: Times serif, ~9 pt base, vector PDF with TrueType fonts
# (fonttype 42), 600 dpi raster export, thin spines, colorblind-safe palette
# (Okabe-Ito). Sizes follow IEEE column geometry: 3.5 in single column,
# ~7.16 in double column; the side-by-side minipages in the supplement are
# 0.48\textwidth (~3.43 in) and the scalability minipage is 0.8\textwidth
# (~5.73 in).
# ---------------------------------------------------------------------------
plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "font.size": 9, "axes.labelsize": 9, "axes.titlesize": 9,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 7.5,
    "figure.dpi": 600, "savefig.dpi": 600,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    "axes.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "pdf.fonttype": 42, "ps.fonttype": 42,
    "lines.linewidth": 1.2, "lines.markersize": 5,
})

# Okabe-Ito colorblind-safe palette; consistent method -> color mapping.
COLORS = {
    "LLM-Raw":         "#0072B2",  # blue
    "LLM-Schema":      "#56B4E9",  # sky blue
    "LLM-Reflect":     "#E69F00",  # orange        (vague channel)
    "LLM-Reflect-Log": "#009E73",  # bluish green  (log channel)
    "LLM-Rule":        "#0072B2",  # blue          (rule gate)
    "Template":        "#999999",  # gray
    "VeriChain":       "#D55E00",  # vermillion    (precise channel)
}

METHODS_ALL = ["LLM-Raw", "LLM-Schema", "LLM-Reflect", "LLM-Reflect-Log",
               "LLM-Rule", "Template", "VeriChain"]
REPAIR_METHODS = ["LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule", "VeriChain"]

# Designed ground-truth violation count k and tracked-instance count K
# (Eq. (12)) per adversarial scenario, from the scenario design tables in
# Supplementary Material (per-scenario K; the candidate-dependent tracked
# counts measured at verification time fluctuate slightly around these).
# S11-S15:  k = {1,1,2,3,5};  S21-S30: k = {1,1,2,2,3,3,4,4,5,5};
# S31-S40:  k = {1,1,2,2,3,3,4,4,5,5} (two scenarios per k).
DESIGNED_K = dict(zip([11, 12, 13, 14, 15], [1, 1, 2, 3, 5]))
DESIGNED_K.update(dict(zip(range(21, 31), [1, 1, 2, 2, 3, 3, 4, 4, 5, 5])))
DESIGNED_K.update(dict(zip(range(31, 41), [1, 1, 2, 2, 3, 3, 4, 4, 5, 5])))
K_LEVELS = [1, 2, 3, 4, 5]
SCENARIO_K = {
    11: 15, 12: 17, 13: 13, 14: 15, 15: 13,
    21: 12, 22: 11, 23: 16, 24: 13, 25: 16,
    26: 15, 27: 13, 28: 17, 29: 20, 30: 17,
    31: 9, 32: 9, 33: 10, 34: 14, 35: 13,
    36: 18, 37: 21, 38: 20, 39: 22, 40: 23,
}


def tier_of(sid):
    """Six-tier partitioning by scenario id (see manuscript Section VI)."""
    if 1 <= sid <= 5:
        return "Simple"
    if 6 <= sid <= 10:
        return "Medium"
    if 11 <= sid <= 15:
        return "Adversarial"
    if 16 <= sid <= 20:
        return "Edge"
    if 21 <= sid <= 30:
        return "Adv-X"
    if 31 <= sid <= 40:
        return "A-P"
    raise ValueError(f"unknown scenario id {sid}")


TIER_ORDER = ["Simple", "Medium", "Adversarial", "Edge", "Adv-X", "A-P"]

# Scalability sweep (separate measurement; must match manuscript Table VIII).
# Config sweep: |N|=10 fixed, |V| in {5,10,20,40,60,80,100}.
# Infra sweep:  |V|=40 fixed, |N| in {2,5,10,25,50}.
# K = number of tracked constraint instances, Eq. (12) of the manuscript.
SCALABILITY_DATA = {
    "config_sweep": {
        "V":    [5, 10, 20, 40, 60, 80, 100],
        "K":    [54, 82, 136, 242, 348, 455, 562],
        "smt":  [25.3, 48.4, 95.2, 189.3, 282.9, 376.1, 470.6],
        "rule": [0.10, 0.16, 0.29, 0.63, 1.17, 1.88, 2.67],
    },
    "infra_sweep": {
        "N":    [2, 5, 10, 25, 50],
        "K":    [216, 229, 243, 288, 361],
        "smt":  [76.4, 118.2, 188.8, 401.4, 755.6],
        "rule": [0.50, 0.56, 0.61, 0.85, 1.19],
    },
}
LLM_CALL_LATENCY_MS = 6.7e3  # mean latency of a single LLM call (Raw/Schema)

# Calibration inputs verified against the benchmark (Section VI, RQ2):
# direct estimate 40/41 = 0.976; least-squares estimate 0.957 (SSE 0.0015).
P_LS = 0.957   # least-squares fit of 1-(1-p^k)^M to VeriChain per-k rates
M_REPAIRS = 3  # repair budget M

# Manuscript reference values (Tables IV, V, VI and Section VI). Used ONLY
# for the printed consistency check; measured data always takes precedence.
EXPECTED = {
    "success_rate": {"LLM-Raw": 31.5, "LLM-Schema": 31.5, "LLM-Reflect": 84.0,
                     "LLM-Reflect-Log": 90.5, "LLM-Rule": 98.5,
                     "Template": 37.5, "VeriChain": 99.5},
    "intercepted": {"LLM-Reflect": 138, "LLM-Reflect-Log": 141,
                    "LLM-Rule": 139, "VeriChain": 142},
    "repaired": {"LLM-Reflect": 106, "LLM-Reflect-Log": 122,
                 "LLM-Rule": 136, "VeriChain": 141},
    "per_k_vague":  [83.3, 96.0, 60.0, 75.0, 60.0],   # LLM-Reflect, S11-S40
    "per_k_logs":   [93.3, 96.0, 64.0, 100.0, 72.0],  # LLM-Reflect-Log
    "per_k_precise": [100.0, 100.0, 96.0, 100.0, 100.0],  # VeriChain
    "per_k_rule":   [100.0, 100.0, 100.0, 95.0, 92.0],    # LLM-Rule
}


# ---------------------------------------------------------------------------
# Data loading and derivation
# ---------------------------------------------------------------------------

def load_results(path):
    """Load and validate the benchmark file; fail loudly, never fall back."""
    if not path or not os.path.exists(path):
        sys.exit(f"[plot_figures] ERROR: results file '{path}' not found. "
                 "Re-run run_evaluation.py first; no fallback data is used.")
    with open(path) as f:
        res = json.load(f)
    if "raw" not in res:
        sys.exit("[plot_figures] ERROR: results file has no 'raw' section.")
    missing = [m for m in METHODS_ALL if m not in res["raw"]]
    if missing:
        sys.exit(f"[plot_figures] ERROR: methods missing in results: {missing}")
    for m in METHODS_ALL:
        ids = sorted(e["id"] for e in res["raw"][m])
        if ids != list(range(1, 41)):
            sys.exit(f"[plot_figures] ERROR: {m} covers ids {ids[0]}..{ids[-1]}"
                     f" ({len(ids)} entries), expected S1..S40.")
    print(f"[plot_figures] measured data: {path} "
          f"(model {res.get('config', {}).get('model', 'unknown')}, "
          f"{res.get('config', {}).get('n_runs', '?')} runs/scenario)")
    return res


def runs_of(raw, method, ids=None):
    """Flatten per-run records of one method, optionally restricted by id set."""
    for e in raw[method]:
        if ids is None or e["id"] in ids:
            for r in e["runs"]:
                yield e["id"], r


def compute_stats(res):
    """Recompute every number shown in the figures from raw run records."""
    raw = res["raw"]
    S = {}
    for m in METHODS_ALL:
        runs = list(runs_of(raw, m))
        inter = sum(r["intercepted"] for _, r in runs)
        rep = sum(r["repaired"] for _, r in runs)
        lat = [r["latency"] for _, r in runs]
        S[m] = {
            "n": len(runs),
            "success_rate": 100.0 * sum(r["success"] for _, r in runs) / len(runs),
            "avg_latency": float(np.mean(lat)),
            "intercepted": inter,
            "repaired": rep,
            "repair_rate": 100.0 * rep / inter if inter else None,
        }
        # per-tier success rates (six tiers, manuscript Table V)
        tier_rates = {}
        for t in TIER_ORDER:
            tr = [r for sid, r in runs_of(raw, m) if tier_of(sid) == t]
            tier_rates[t] = 100.0 * sum(r["success"] for r in tr) / len(tr)
        S[m]["tiers"] = tier_rates

    # Per-designed-k repair rates, pooled over the scenarios with designed
    # violations, S11-S15 and S21-S40 (caption of fig_phase / fig_calibration).
    per_k = {}
    for m in ["LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule", "VeriChain"]:
        rates = []
        for k in K_LEVELS:
            inter = rep = 0
            for e in raw[m]:
                if DESIGNED_K.get(e["id"]) == k:
                    for r in e["runs"]:
                        inter += r["intercepted"]
                        rep += r["repaired"]
            rates.append(100.0 * rep / inter if inter else float("nan"))
        per_k[m] = rates

    # Representative K (tracked constraint instances, Eq. (12)) per k level,
    # from the designed per-scenario values of the scenario tables
    # (Supplementary Material): min / median / max over scenarios of that k.
    # Needed for the uniform-prior worst case 1-(1-p^k/binom(K,k))^M.
    K_band = {k: [] for k in K_LEVELS}
    for sid, k in DESIGNED_K.items():
        K_band[k].append(SCENARIO_K[sid])
    K_repr = {k: (min(v), int(round(median(v))), max(v))
              for k, v in K_band.items()}

    # Direct calibration estimate: repair rounds whose input candidate carries
    # exactly one violation, precise channel (VeriChain).
    sv_succ = sv_tot = 0
    for e in raw["VeriChain"]:
        for r in e["runs"]:
            rounds = r["rounds"]
            for i in range(len(rounds) - 1):
                rd = rounds[i]
                if (rd["stage"] == "verify" and not rd["ok"]
                        and rd["n_violations"] == 1):
                    sv_tot += 1
                    if rounds[i + 1]["ok"]:
                        sv_succ += 1
    S["direct_estimate"] = (sv_succ, sv_tot)

    # Least-squares fit of 1-(1-p^k)^M to the measured precise-channel rates.
    ks = np.asarray(K_LEVELS, dtype=float)
    meas = np.asarray(per_k["VeriChain"]) / 100.0
    grid = np.linspace(0.80, 1.0, 4001)
    sse = np.array([np.sum((meas - (1 - (1 - p ** ks) ** M_REPAIRS)) ** 2)
                    for p in grid])
    p_ls = float(grid[int(np.argmin(sse))])
    S["ls_estimate"] = (p_ls, float(np.min(sse)))

    S["per_k"] = per_k
    S["K_repr"] = K_repr
    return S


def check_against_manuscript(S):
    """Print a consistency check of recomputed values vs manuscript Tables
    IV-VI. A mismatch means the manuscript numbers are stale, so warn loudly
    (the figures themselves always use the measured data)."""
    n_warn = 0
    print("\n[check] consistency vs manuscript reference values")
    for m in METHODS_ALL:
        got = S[m]["success_rate"]
        exp = EXPECTED["success_rate"][m]
        flag = "" if abs(got - exp) < 0.11 else "  <-- MISMATCH"
        n_warn += bool(flag)
        print(f"  success {m:16s} {got:5.1f}%  (paper {exp:.1f}%){flag}")
    for m in REPAIR_METHODS:
        gi, gr = S[m]["intercepted"], S[m]["repaired"]
        ei, er = EXPECTED["intercepted"][m], EXPECTED["repaired"][m]
        flag = "" if (gi == ei and gr == er) else "  <-- MISMATCH"
        n_warn += bool(flag)
        print(f"  repair  {m:16s} {gr}/{gi}        (paper {er}/{ei}){flag}")
    for m, key in [("LLM-Reflect", "per_k_vague"),
                   ("LLM-Reflect-Log", "per_k_logs"),
                   ("LLM-Rule", "per_k_rule"),
                   ("VeriChain", "per_k_precise")]:
        got = [round(v, 1) for v in S["per_k"][m]]
        exp = EXPECTED[key]
        flag = "" if np.allclose(got, exp, atol=0.11) else "  <-- MISMATCH"
        n_warn += bool(flag)
        print(f"  per-k   {m:16s} {got} (paper {exp}){flag}")
    s, t = S["direct_estimate"]
    p_ls, sse = S["ls_estimate"]
    print(f"  calibration: direct {s}/{t} = {s/t:.3f} (paper 40/41 = 0.976), "
          f"least squares p = {p_ls:.3f}, SSE = {sse:.4f} (paper 0.957/0.0015)")
    if n_warn:
        print(f"[check] {n_warn} MISMATCHES: update the manuscript numbers or "
              "confirm you are plotting a newer run.", file=sys.stderr)
    else:
        print("[check] all reference values reproduced exactly.")


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

def save(fig, outdir, name):
    fig.savefig(os.path.join(outdir, name + ".pdf"), format="pdf")
    fig.savefig(os.path.join(outdir, name + ".png"), format="png")
    plt.close(fig)
    print(f"  saved {name}.pdf/.png")


def fig_repair(S, outdir):
    """Stacked interception bars split into repaired / failed-to-repair."""
    fig, ax = plt.subplots(figsize=(3.5, 2.3))
    x = np.arange(len(REPAIR_METHODS))
    fixed = [S[m]["repaired"] for m in REPAIR_METHODS]
    failed = [S[m]["intercepted"] - S[m]["repaired"] for m in REPAIR_METHODS]
    ax.bar(x, fixed, 0.55, color="#009E73", edgecolor="black", linewidth=0.4,
           zorder=3, label="Repaired")
    ax.bar(x, failed, 0.55, bottom=fixed, color="#D55E00", edgecolor="black",
           linewidth=0.4, zorder=3, hatch="//", label="Failed to repair")
    for i, m in enumerate(REPAIR_METHODS):
        tot = S[m]["intercepted"]
        ax.text(i, fixed[i] / 2, f"{fixed[i]}", ha="center", va="center",
                fontsize=8, fontweight="bold", color="white")
        if failed[i] >= 12:
            ax.text(i, fixed[i] + failed[i] / 2, f"{failed[i]}", ha="center",
                    va="center", fontsize=8, fontweight="bold", color="white")
        ax.text(i, tot + 2.5, f"{100.0 * fixed[i] / tot:.1f}%", ha="center",
                va="bottom", fontsize=7.5, fontweight="bold")
    labels = ["LLM-\nReflect", "LLM-Reflect-\nLog", "LLM-\nRule",
              "VeriChain\n(ours)"]
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7.5)
    ax.set_ylabel("Intercepted candidates")
    ax.set_ylim(0, max(S[m]["intercepted"] for m in REPAIR_METHODS) + 22)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2,
              frameon=False, fontsize=7.5,
              handlelength=1.2, handletextpad=0.4)
    ax.grid(axis="y", linewidth=0.3, alpha=0.4, zorder=0)
    save(fig, outdir, "fig_repair")


def fig_latency(S, outdir):
    """Average latency vs end-to-end success rate, all seven methods."""
    fig, ax = plt.subplots(figsize=(3.5, 2.6))
    # LLM-Raw and LLM-Schema coincide at (6.75 s, 31.5%): draw Schema as an
    # open marker so both remain visible, with one combined label.
    lat_sr = {m: (S[m]["avg_latency"], S[m]["success_rate"])
              for m in METHODS_ALL}
    # points: VeriChain star last (topmost), LLM-Rule above the star's edge
    for m in ["Template", "LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule",
              "VeriChain"]:
        lat, sr = lat_sr[m]
        star = m == "VeriChain"
        ax.scatter(lat, sr, marker="*" if star else "o",
                   s=120 if star else 45, c=COLORS[m], edgecolors="black",
                   linewidths=1.0 if star else 0.5,
                   zorder=11 if star else (10 if m == "LLM-Rule" else 5))
    lat_r, sr_r = lat_sr["LLM-Raw"]
    ax.scatter(lat_r, sr_r, marker="o", s=45, c=COLORS["LLM-Raw"],
               edgecolors="black", linewidths=0.5, zorder=5)
    lat_s, sr_s = lat_sr["LLM-Schema"]
    ax.scatter(lat_s, sr_s, marker="o", s=58, facecolors="none",
               edgecolors=COLORS["LLM-Schema"], linewidths=1.1, zorder=6)
    # labels: direct labels where space allows, leader lines in the cluster
    ax.text(0.35, 41.5, "Template", fontsize=7, color=COLORS["Template"],
            ha="left")
    ax.text(lat_r + 0.4, sr_r - 6.0, "LLM-Raw / LLM-Schema", fontsize=7,
            color="#0072B2", ha="left")
    ax.text(0.5, 109.2, "VeriChain (ours)", fontsize=7.5, fontweight="bold",
            color=COLORS["VeriChain"], ha="left", va="top")
    ax.text(0.5, 105.4, "(Pareto-optimal among\ncorrecting methods)",
            fontsize=6.5, fontstyle="italic", color="#333333", ha="left",
            va="top")
    leader = {"LLM-Rule": (9.0, 92.0), "LLM-Reflect-Log": (10.6, 83.0),
              "LLM-Reflect": (17.1, 73.5)}
    for m, (tx, ty) in leader.items():
        ax.annotate(m, xy=lat_sr[m], xytext=(tx, ty), fontsize=7, ha="center",
                    color=COLORS[m],
                    arrowprops=dict(arrowstyle="-", color="#888888", lw=0.6))
    ax.set_xlabel("Average end-to-end latency (s)")
    ax.set_ylabel("Success rate (%)")
    ax.set_xlim(-0.6, 19.5)
    ax.set_ylim(20, 110)
    ax.grid(linewidth=0.3, alpha=0.4, zorder=0)
    save(fig, outdir, "fig_latency")


def fig_phase(S, outdir):
    """Repair success vs designed concurrent violations k, per feedback
    channel; pooled over the scenarios with designed violations,
    S11-S15 and S21-S40."""
    fig, ax = plt.subplots(figsize=(3.3, 2.6))
    series = [("LLM-Reflect", "vague (binary)", "o", "-"),
              ("LLM-Reflect-Log", "symptom-level logs", "s", "--"),
              ("LLM-Rule", "precise diagnostics (LLM-Rule)", "D", ":"),
              ("VeriChain", "precise diagnostics (VeriChain)", "^", "-.")]
    for m, label, marker, ls in series:
        ax.plot(K_LEVELS, S["per_k"][m], linestyle=ls, marker=marker,
                color=COLORS[m], markeredgecolor="black",
                markeredgewidth=0.4, label=label, zorder=5)
    ax.annotate("anti-prior S31: 0/5\nrepaired despite $k{=}1$",
                xy=(1, S["per_k"]["LLM-Reflect"][0]), xytext=(1.4, 37),
                fontsize=6.8, color=COLORS["LLM-Reflect"],
                arrowprops=dict(arrowstyle="->",
                                color=COLORS["LLM-Reflect"], lw=0.7))
    ax.set_xlabel("Designed concurrent violations $k$")
    ax.set_ylabel("Repair success rate (%)")
    ax.set_xticks(K_LEVELS)
    ax.set_ylim(0, 108)
    ax.legend(loc="lower right", frameon=False, fontsize=6.4,
              handlelength=1.6, handletextpad=0.4, labelspacing=0.25)
    ax.grid(linewidth=0.3, alpha=0.4, zorder=0)
    save(fig, outdir, "fig_phase")


def fig_calibration(S, outdir):
    """Calibrated model curves 1-(1-p^k)^M (precise) and the uniform-prior
    worst case 1-(1-p^k/binom(K,k))^M (vague), vs measured per-k rates."""
    ks = np.asarray(K_LEVELS, dtype=float)
    p_ls, _ = S["ls_estimate"]
    precise_curve = 100.0 * (1 - (1 - p_ls ** ks) ** M_REPAIRS)
    vague_lo, vague_mid, vague_hi = [], [], []
    for k in K_LEVELS:
        lo, med, hi = S["K_repr"][k]
        def wc(K):
            return 100.0 * (1 - (1 - p_ls ** k / comb(K, k)) ** M_REPAIRS)
        vague_lo.append(wc(hi))    # larger K -> smaller binomial denominator
        vague_mid.append(wc(med))
        vague_hi.append(wc(lo))
    fig, ax = plt.subplots(figsize=(3.3, 2.75))
    ax.plot(ks, precise_curve, "-", color=COLORS["VeriChain"], zorder=4,
            label=r"precise $1-(1-\hat{p}^{k})^{M}$")
    ax.plot(ks, S["per_k"]["VeriChain"], "^", color=COLORS["VeriChain"],
            markeredgecolor="black", markeredgewidth=0.4, linestyle="none",
            zorder=6, label="VeriChain measured")
    ax.fill_between(ks, vague_lo, vague_hi, color=COLORS["LLM-Reflect"],
                    alpha=0.18, zorder=1)
    ax.plot(ks, vague_mid, "--", color=COLORS["LLM-Reflect"], zorder=4,
            label=r"vague $1-(1-\hat{p}^{k}/\binom{K}{k})^{M}$")
    ax.plot(ks, S["per_k"]["LLM-Reflect"], "o", color=COLORS["LLM-Reflect"],
            markeredgecolor="black", markeredgewidth=0.4, linestyle="none",
            zorder=6, label="LLM-Reflect measured")
    ax.annotate("", xy=(2.92, 59), xytext=(2.92, 3),
                arrowprops=dict(arrowstyle="<->", color="#666666", lw=0.8))
    ax.text(3.08, 28, "gap = informed\nprior", fontsize=6.8,
            fontstyle="italic", color="#333333", ha="left", va="center")
    ax.text(0.98, 0.87, f"$\\hat{{p}}={p_ls:.3f}$, $M={M_REPAIRS}$",
            transform=ax.transAxes, ha="right", va="top", fontsize=7.5)
    ax.set_xlabel("Designed concurrent violations $k$")
    ax.set_ylabel("Repair success rate (%)")
    ax.set_xticks(K_LEVELS)
    ax.set_ylim(0, 108)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2,
              frameon=False, fontsize=6.4, handlelength=1.6,
              handletextpad=0.3, columnspacing=0.8)
    ax.grid(linewidth=0.3, alpha=0.4, zorder=0)
    save(fig, outdir, "fig_calibration")


def fig_scalability(data, outdir):
    """Gate runtime (log ms, left axis) and tracked instances K (linear,
    right axis) for the configuration and infrastructure sweeps. The LLM
    generation latency (~6.7 s/call) is overlaid as a reference line."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(5.6, 2.45))
    fig.subplots_adjust(wspace=0.52)
    for ax, sweep, xkey, xlab in (
            (ax1, data["config_sweep"], "V", r"Configuration size $|V|$"),
            (ax2, data["infra_sweep"], "N",
             r"Infrastructure size $|\mathcal{N}|$")):
        x = sweep[xkey]
        ax.plot(x, sweep["smt"], "o-", color="#0072B2", zorder=5,
                markeredgecolor="black", markeredgewidth=0.4,
                label="SMT gate")
        ax.plot(x, sweep["rule"], "s--", color="#009E73", zorder=5,
                markeredgecolor="black", markeredgewidth=0.4,
                label="Rule gate")
        ax.axhline(LLM_CALL_LATENCY_MS, color="#D55E00", linestyle=":",
                   linewidth=1.2, zorder=3)
        ax.set_yscale("log")
        ax.set_ylim(0.05, 5e4)
        ax.set_xlabel(xlab)
        if ax is ax1:
            ax.set_ylabel("Verification runtime (ms)")
        ax.grid(linewidth=0.3, alpha=0.4, zorder=0, which="both")
        # Twin axis: tracked constraint instances K, linear, full tick set.
        axK = ax.twinx()
        axK.spines["right"].set_visible(True)
        axK.plot(x, sweep["K"], "^-", color="#666666", alpha=0.85, zorder=4,
                 markeredgecolor="black", markeredgewidth=0.4,
                 label="$K$ (tracked)")
        axK.set_ylabel("$K$ (tracked instances)")
        axK.tick_params(axis="y", colors="#666666")
        axK.yaxis.label.set_color("#666666")
        axK.set_ylim(0, max(sweep["K"]) * 1.18)
        axK.yaxis.set_major_locator(plt.MaxNLocator(4, integer=True))
        if ax is ax1:
            from matplotlib.lines import Line2D
            proxy = Line2D([0], [0], color="#D55E00", linestyle=":",
                           linewidth=1.2)
            h1, l1 = ax.get_legend_handles_labels()
            h2, l2 = axK.get_legend_handles_labels()
            ax.legend(h1 + h2 + [proxy],
                      l1 + l2 + ["LLM gen. $\\approx$ 6.7 s/call"],
                      loc="lower center", bbox_to_anchor=(0.45, 1.0),
                      ncol=2, frameon=False, fontsize=7.2,
                      handlelength=1.6, handletextpad=0.4,
                      columnspacing=0.8)
    save(fig, outdir, "fig_scalability")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results.json",
                    help="benchmark output of run_evaluation.py (required)")
    ap.add_argument("--scalability", default=None,
                    help="optional JSON replacing the Table VIII sweep data")
    ap.add_argument("--outdir", default="figs")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    res = load_results(args.results)
    S = compute_stats(res)
    check_against_manuscript(S)

    scal = SCALABILITY_DATA
    if args.scalability:
        if not os.path.exists(args.scalability):
            sys.exit(f"[plot_figures] ERROR: '{args.scalability}' not found.")
        with open(args.scalability) as f:
            scal = json.load(f)
        print(f"[plot_figures] scalability sweep: {args.scalability}")
    else:
        print("[plot_figures] scalability sweep: embedded Table VIII values")

    fig_repair(S, args.outdir)
    fig_latency(S, args.outdir)
    fig_phase(S, args.outdir)
    fig_calibration(S, args.outdir)
    fig_scalability(scal, args.outdir)
    print("All 5 figures generated.")


if __name__ == "__main__":
    main()
