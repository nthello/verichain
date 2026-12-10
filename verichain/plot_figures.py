# plot_figures.py — generates the IEEE-style figures for the manuscript.
#
#   fig_overall.pdf      overall success rate across all seven methods
#   fig_tiers.pdf        success rate by complexity tier
#   fig_repair.pdf       interception and repair of erroneous configurations
#   fig_phase.pdf        repair success vs. concurrent violations k
#                        (including the k-dense extension S21–S30)
#   fig_calibration.pdf  observed vs. model-predicted repair success
#   fig_scalability.pdf  verifier runtime vs. |V| and vs. |N|
#   fig_latency.pdf      latency–accuracy plane
#
# Data sources: results.json (authoritative), calibration.json,
# scalability.json. Figures that lack their data file are skipped with a
# warning instead of failing, so the manuscript can be re-built at any
# stage of the re-run.
#
# Usage:  python3 plot_figures.py [--results results.json]
#                                 [--calibration calibration.json]
#                                 [--scalability scalability.json]
#                                 [--outdir figs]

import argparse
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "font.size": 9, "axes.labelsize": 9, "axes.titlesize": 10,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 7.5,
    "figure.dpi": 600, "savefig.dpi": 600,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    "axes.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "pdf.fonttype": 42, "ps.fonttype": 42,
})

METHODS = ["LLM-Raw", "LLM-Schema", "LLM-Reflect", "LLM-Reflect-Log",
           "LLM-Rule", "Template", "VeriChain"]
LABELS = {"LLM-Raw": "LLM-Raw", "LLM-Schema": "LLM-Schema",
          "LLM-Reflect": "LLM-Reflect", "LLM-Reflect-Log": "LLM-Reflect-Log",
          "LLM-Rule": "LLM-Rule", "Template": "Template",
          "VeriChain": "VeriChain\n(Ours)"}
COLORS = {"LLM-Raw": "#4472C4", "LLM-Schema": "#5B9BD5",
          "LLM-Reflect": "#ED7D31", "LLM-Reflect-Log": "#F4B183",
          "LLM-Rule": "#70AD47", "Template": "#A5A5A5",
          "VeriChain": "#C00000"}
# Six display tiers, keyed by scenario-ID range (per_type in results.json
# merges all adversarial scenarios into one bucket, so the tiers are
# computed from the raw per-scenario entries instead).
TIERS = [("Simple", range(1, 6)), ("Med.", range(6, 11)),
         ("Adv.", range(11, 16)), ("Edge", range(16, 21)),
         ("Adv-X", range(21, 31)), ("A-P", range(31, 41))]


def tier_rates(res, method):
    """Success rate (%) per display tier, from raw per-scenario runs."""
    rates = []
    for _, idr in TIERS:
        ok = tot = 0
        for entry in res["raw"][method]:
            if entry["id"] in idr:
                tot += len(entry["runs"])
                ok += sum(1 for r in entry["runs"] if r["success"])
        rates.append(100.0 * ok / tot if tot else 0.0)
    return rates

# designed k per adversarial scenario (core S11–S15 + extension S21–S30
# + anti-prior tier S31–S40)
DESIGNED_K = {11: 1, 12: 1, 13: 2, 14: 3, 15: 5,
              21: 1, 22: 1, 23: 2, 24: 2, 25: 3, 26: 3,
              27: 4, 28: 4, 29: 5, 30: 5,
              31: 1, 32: 1, 33: 2, 34: 2, 35: 3, 36: 3,
              37: 4, 38: 4, 39: 5, 40: 5}


def load_results(path):
    if not path or not os.path.exists(path):
        print(f"[plot_figures] WARNING: {path} not found; "
              f"skipping results-based figures")
        return None
    with open(path) as f:
        res = json.load(f)
    present = [m for m in METHODS if m in res.get("aggregate", {})]
    print(f"[plot_figures] using measured data from {path} "
          f"(methods present: {', '.join(present)})")
    return res, present


def savefig(fig, outdir, name):
    path = os.path.join(outdir, name)
    fig.savefig(path)
    plt.close(fig)
    print(f"  wrote {path}")


# ---------------------------------------------------------------------------
def fig_overall(res, present, outdir):
    fig, ax = plt.subplots(figsize=(3.5, 2.6))
    vals = [res["aggregate"][m]["success_rate"] for m in present]
    bars = ax.bar([LABELS[m] for m in present], vals,
                  color=[COLORS[m] for m in present], width=0.62)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 2.5, f"{v:.0f}%",
                ha="center", fontsize=7.5, fontweight="bold")
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 118)
    ax.tick_params(axis="x", rotation=25)
    for lbl in ax.get_xticklabels():
        lbl.set_ha("right")
        lbl.set_rotation_mode("anchor")
    ax.grid(axis="y", alpha=0.25, linewidth=0.5)
    savefig(fig, outdir, "fig_overall.pdf")


def fig_tiers(res, present, outdir):
    fig, ax = plt.subplots(figsize=(3.5, 3.0))
    x = np.arange(len(TIERS))
    w = 0.82 / len(present)
    for i, m in enumerate(present):
        vals = tier_rates(res, m)
        ax.bar(x + (i - (len(present) - 1) / 2) * w, vals, w,
               label=LABELS[m].replace("\n", " "), color=COLORS[m])
    ax.set_xticks(x)
    ax.set_xticklabels([t for t, _ in TIERS])
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 112)
    ax.grid(axis="y", alpha=0.25, linewidth=0.5)
    ax.legend(ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0),
              frameon=False, columnspacing=0.9, handlelength=1.2,
              handletextpad=0.4)
    savefig(fig, outdir, "fig_tiers.pdf")


def fig_repair(res, present, outdir):
    iterative = [m for m in ["LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule",
                             "VeriChain"] if m in present]
    if not iterative:
        return
    fig, ax = plt.subplots(figsize=(3.5, 2.8))
    x = np.arange(len(iterative))
    caught = [res["aggregate"][m]["intercepted"] for m in iterative]
    fixed = [res["aggregate"][m]["repaired"] for m in iterative]
    ax.bar(x, fixed, 0.52, label="Repaired", color="#70AD47")
    ax.bar(x, [c - f for c, f in zip(caught, fixed)], 0.52, bottom=fixed,
           label="Failed to repair", color="#C00000", hatch="//", alpha=0.85)
    for i, (c, f) in enumerate(zip(caught, fixed)):
        rate = 100.0 * f / c if c else 0.0
        ax.text(i, c + 4, f"{rate:.1f}%", ha="center",
                fontsize=8, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels([LABELS[m].replace("\n", " ") for m in iterative],
                       rotation=20)
    for lbl in ax.get_xticklabels():
        lbl.set_ha("right")
        lbl.set_rotation_mode("anchor")
    ax.set_ylabel("Number of Errors")
    ax.set_ylim(0, max(caught, default=1) * 1.32 + 4)
    ax.legend(frameon=False, loc="upper left", fontsize=7.5)
    ax.grid(axis="y", alpha=0.25, linewidth=0.5)
    savefig(fig, outdir, "fig_repair.pdf")


def fig_phase(res, present, outdir):
    """Repair success rate vs. designed k, per iterative method."""
    iterative = [m for m in ["LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule",
                             "VeriChain"] if m in present]
    ks = sorted(set(DESIGNED_K.values()))
    fig, ax = plt.subplots(figsize=(3.5, 2.5))
    markers = {"LLM-Reflect": "o", "LLM-Reflect-Log": "D",
               "LLM-Rule": "s", "VeriChain": "s"}
    # Per-point labels only where they do not collide: the two flat top
    # lines (LLM-Rule, VeriChain, both >=92% everywhere) carry no labels;
    # the vague/log channels are labelled below/above their markers.
    LABEL_POS = {"LLM-Reflect": (0, -14), "LLM-Reflect-Log": (0, 8)}
    SKIP = {("LLM-Reflect", 2), ("LLM-Reflect-Log", 2),  # shared 96% point
            ("LLM-Reflect-Log", 4),                      # on the 100% line
            ("LLM-Reflect-Log", 1),                      # labelled manually
            ("LLM-Reflect-Log", 3),                      # labelled manually
            ("LLM-Reflect-Log", 5)}                      # labelled manually
    # k=1 of LLM-Reflect-Log is left unlabelled on purpose: its marker sits
    # between the two ascending channel lines and the 100% line, so any
    # label position would touch a curve (the value, 93%, is in the text).
    MANUAL = [("LLM-Reflect-Log", 3, (-14, -3), "right"),  # left of marker
              ("LLM-Reflect-Log", 5, (10, -2), "left")]    # right of marker
    all_rates = {}
    for m in iterative:
        rates = []
        for k in ks:
            rep = inter = 0
            for entry in res["raw"][m]:
                if entry["id"] in DESIGNED_K and DESIGNED_K[entry["id"]] == k:
                    inter += sum(1 for r in entry["runs"] if r["intercepted"])
                    rep += sum(1 for r in entry["runs"] if r["repaired"])
            rates.append(100.0 * rep / inter if inter else np.nan)
        all_rates[m] = rates
        ax.plot(ks, rates, marker=markers[m], color=COLORS[m],
                label=LABELS[m].replace("\n", " "), linewidth=1.4,
                markersize=5)
        for k, v in zip(ks, rates):
            if np.isnan(v) or m not in LABEL_POS or (m, k) in SKIP:
                continue
            ax.annotate(f"{v:.0f}%", (k, v), textcoords="offset points",
                        xytext=LABEL_POS[m], ha="center", fontsize=7.5,
                        fontweight="bold", color=COLORS[m])
    # single label for the shared 96% point of the two middle channels
    if "LLM-Reflect" in all_rates and "LLM-Reflect-Log" in all_rates:
        ax.annotate("96%", (2, all_rates["LLM-Reflect"][1]),
                    textcoords="offset points", xytext=(0, -14),
                    ha="center", fontsize=7.5, fontweight="bold",
                    color="#7F7F7F")
    for m, k, off, ha in MANUAL:
        v = all_rates.get(m, [np.nan] * len(ks))[ks.index(k)]
        if not np.isnan(v):
            ax.annotate(f"{v:.0f}%", (k, v), textcoords="offset points",
                        xytext=off, ha=ha, fontsize=7.5, fontweight="bold",
                        color=COLORS[m])
    ax.set_xlabel("Number of Concurrent Violations $k$")
    ax.set_ylabel("Repair Success Rate (%)")
    ax.set_xticks(ks)
    ax.set_ylim(-8, 118)
    ax.grid(alpha=0.25, linewidth=0.5)
    ax.legend(frameon=False, loc="lower left")
    savefig(fig, outdir, "fig_phase.pdf")


def fig_calibration(calib_path, outdir):
    if not calib_path or not os.path.exists(calib_path):
        print("[plot_figures] calibration.json not found; "
              "skipping fig_calibration")
        return
    with open(calib_path) as f:
        cal = json.load(f)
    ks = sorted(int(k) for k in cal["predicted"]["precise"].keys())
    fig, ax = plt.subplots(figsize=(3.5, 3.0))

    kf = np.linspace(min(ks), max(ks), 200)
    M = cal["M"]
    p = cal["p_hat_curve"]
    ax.plot(kf, [100 * (1 - (1 - p ** k) ** M) for k in kf], "-",
            color=COLORS["VeriChain"], linewidth=1.4,
            label=f"Precise model, $\\hat{{p}}$={p:.2f}")
    vague_pts = [100 * cal["predicted"]["vague"][str(k)]
                 if cal["predicted"]["vague"].get(str(k)) is not None
                 else np.nan for k in ks]
    ax.plot(ks, vague_pts, "o--", color=COLORS["LLM-Reflect"],
            label="Vague model", markersize=5)

    for m, mk in [("VeriChain", "s"), ("LLM-Reflect", "o"),
                  ("LLM-Reflect-Log", "D")]:
        obs = cal["observed"].get(m, {})
        xs = [int(k) for k in ks if obs.get(str(k)) is not None]
        ys = [100 * obs[str(k)] for k in xs]
        if xs:
            ax.scatter(xs, ys, marker=mk, s=42, facecolors="none",
                       edgecolors=COLORS[m], linewidths=1.4,
                       label=f"{m} (observed)")
    ax.set_xlabel("Number of Concurrent Violations $k$")
    ax.set_ylabel("Repair Success Rate (%)")
    ax.set_xticks(ks)
    ax.set_ylim(-8, 118)
    ax.grid(alpha=0.25, linewidth=0.5)
    # the empty region is the lower right: for x>2.5 the vague model
    # hugs the bottom (y<5) and every observed point sits at y>=60,
    # so the legend band y~5-50 over x~2.8-5 touches nothing.  (The
    # left side is data-dense: k=1 points at 23/83/93 and the vague
    # curve descending from (1,23) both cross any left-side band.)
    ax.legend(frameon=False, fontsize=6.6, loc="lower right",
              bbox_to_anchor=(0.985, 0.10), labelspacing=0.32,
              handletextpad=0.5, borderaxespad=0.2, borderpad=0.45)
    savefig(fig, outdir, "fig_calibration.pdf")


def fig_scalability(scal_path, outdir):
    if not scal_path or not os.path.exists(scal_path):
        print("[plot_figures] scalability.json not found; "
              "skipping fig_scalability")
        return
    with open(scal_path) as f:
        scal = json.load(f)
    agg = scal["aggregate"]
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.75))

    for ax, sweep, xkey, xlabel in [
            (axes[0], "vnf", "n_vnfs", "Number of VNF Instances $|V|$"),
            (axes[1], "node", "n_nodes", "Number of Substrate Nodes $|N|$")]:
        rows = [r for r in agg if r["sweep"] == sweep]
        rows.sort(key=lambda r: r[xkey])
        xs = [r[xkey] for r in rows]
        smt = [r["t_smt_ms_mean"] for r in rows]
        rule = [r["t_rule_ms_mean"] for r in rows]
        ax.plot(xs, smt, "s-", color=COLORS["VeriChain"], markersize=4,
                linewidth=1.4, label="SMT verifier (Z3)")
        ax.plot(xs, rule, "o-", color=COLORS["LLM-Rule"], markersize=4,
                linewidth=1.4, label="Rule-based checker")
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel(xlabel)
        ax.grid(alpha=0.25, linewidth=0.5, which="both")
        ax2 = ax.twinx()
        ax2.plot(xs, [r["K"] for r in rows], ":", color="#7F7F7F",
                 linewidth=1.2, label="$K$ (tracked instances)")
        ax2.set_yscale("log")
        ax2.tick_params(colors="#7F7F7F")
        ax2.spines["right"].set_visible(True)
        if sweep == "vnf":
            ax.set_ylabel("Verification time (ms)")
        if sweep == "node":
            ax2.set_ylabel("$K$", color="#7F7F7F")
    # one shared figure-level legend BELOW the panels: no curve can cross it
    h_smt = plt.Line2D([], [], marker="s", color=COLORS["VeriChain"],
                       linewidth=1.4, markersize=4, label="SMT verifier (Z3)")
    h_rule = plt.Line2D([], [], marker="o", color=COLORS["LLM-Rule"],
                        linewidth=1.4, markersize=4, label="Rule-based checker")
    h_k = plt.Line2D([], [], linestyle=":", color="#7F7F7F",
                     linewidth=1.2, label="$K$ (tracked instances)")
    fig.legend(handles=[h_smt, h_rule, h_k], ncol=3, frameon=False,
               loc="lower center", bbox_to_anchor=(0.5, -0.02), fontsize=7.5)
    fig.tight_layout(rect=[0, 0.07, 1, 1])
    savefig(fig, outdir, "fig_scalability.pdf")


def fig_latency(res, present, outdir):
    fig, ax = plt.subplots(figsize=(3.5, 2.8))
    # explicit label placement so every label sits next to ITS OWN
    # marker: LLM-Rule's point (12.70, 98.5) is labelled on its right
    # (placing it below-right, as before, landed it on the
    # LLM-Reflect-Log marker at (13.94, 90.5) and mis-attributed the
    # label); LLM-Reflect-Log is labelled on its left; LLM-Reflect
    # straight below.  The top cluster is pairwise clear:
    # VeriChain's label (upper-left of (12.27, 99.5)) ends at x~12.1,
    # LLM-Rule's label starts at x~13.1.
    PLACE = {"LLM-Raw": ((7, 5), "left"),
             "LLM-Schema": ((7, -11), "left"),
             "LLM-Reflect": ((0, -14), "center"),
             "LLM-Reflect-Log": ((-8, 0), "right"),
             "LLM-Rule": ((8, 1), "left"),
             "Template": ((7, 5), "left"),
             "VeriChain": ((-7, 8), "right")}
    for m in present:
        a = res["aggregate"][m]
        lat = a["avg_latency"] if m != "Template" else 0.0
        ax.scatter(lat, a["success_rate"], s=110, color=COLORS[m],
                   alpha=0.85, edgecolors="white", linewidths=0.8, zorder=3)
        (dx, dy), ha = PLACE.get(m, ((8, 6), "left"))
        ax.annotate(LABELS[m].replace("\n", " "),
                    (lat, a["success_rate"]), textcoords="offset points",
                    xytext=(dx, dy), fontsize=8, ha=ha)
    ax.set_xlabel("Average Latency per Scenario (s)")
    ax.set_ylabel("Success Rate (%)")
    ax.set_xlim(-1.2, 20.5)
    ax.set_ylim(0, 112)
    ax.grid(alpha=0.25, linewidth=0.5)
    savefig(fig, outdir, "fig_latency.pdf")


def fig_architecture(outdir):
    """Module schematic (Fig. 1 of the manuscript). Pure matplotlib, no data."""
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
    fig, ax = plt.subplots(figsize=(10.2, 3.4))
    ax.set_xlim(0, 100); ax.set_ylim(0, 34); ax.axis("off")
    C_IN, C_LLM, C_GATE = "#F2F2F2", "#DCE9F7", "#FDE9D9"
    C_VER, C_REP, EDGE = "#E2EFDA", "#FBE4E4", "#333333"
    y0, h = 14, 13

    def box(x, y, w, hh, title, lines, fc, fs=7.4, tfs=8.0):
        p = FancyBboxPatch((x, y), w, hh,
                           boxstyle="round,pad=0.6,rounding_size=1.2",
                           fc=fc, ec=EDGE, lw=1.0, zorder=2)
        ax.add_patch(p)
        ax.text(x + w / 2, y + hh - 2.6, title, ha="center", va="center",
                fontsize=tfs, fontweight="bold", zorder=3)
        ax.text(x + w / 2, y + (hh - 3.4) / 2, lines, ha="center",
                va="center", fontsize=fs, zorder=3, linespacing=1.35)

    def arrow(x1, y1, x2, y2, label="", fs=6.8, lw=1.2, lofs=(0, 1.4),
              rot=0):
        a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                            mutation_scale=11, color=EDGE, lw=lw, zorder=1)
        ax.add_patch(a)
        if label:
            ax.text((x1 + x2) / 2 + lofs[0], (y1 + y2) / 2 + lofs[1], label,
                    ha="center", va="center", fontsize=fs, style="italic",
                    zorder=3, rotation=rot)

    box(1.5, y0, 12, h, "Operator", "natural-language\nintent", C_IN)
    box(17.5, y0, 16, h, "Module 1\nLLM intent translator", "", C_LLM)
    ax.text(25.5, y0 + 4.2, "system prompt: DSL grammar\n+ disclosed budgets",
            ha="center", va="center", fontsize=6.8, zorder=3, linespacing=1.3)
    box(37.5, y0, 15, h, "Module 2\nGrammar gate", "", C_GATE)
    ax.text(45, y0 + 4.2, "ANTLR4 parser\ntri-view SFC-DSL", ha="center",
            va="center", fontsize=6.8, zorder=3, linespacing=1.3)
    box(56.5, y0, 17.5, h, "Module 3\nVerification gate", "", C_VER)
    ax.text(65.2, y0 + 4.0,
            "SMT (Z3) or rule checker\n11 constraint families\n"
            "per-violation diagnostics", ha="center", va="center",
            fontsize=6.6, zorder=3, linespacing=1.3)
    box(78.5, y0, 13, h, "Deployment", "emulator /\ncontroller\n(deploy-ok)",
        C_IN)
    box(94.2, y0, 5, h, "", "accept", C_VER, fs=7.0)
    box(37.5, 1.5, 36.5, 8, "", "", C_REP)
    ax.text(55.25, 5.5,
            "Module 4: Diagnostic-driven repair loop (budget $M$=3, $T$=0.1)",
            ha="center", va="center", fontsize=7.6, fontweight="bold", zorder=3)

    arrow(14.0, y0 + h / 2, 17.0, y0 + h / 2)
    arrow(34.0, y0 + h / 2, 37.0, y0 + h / 2, "DSL candidate")
    arrow(53.0, y0 + h / 2, 56.0, y0 + h / 2, "parsed model")
    # the M3->Deployment gap is narrow: rotate the label to keep it inside
    arrow(74.5, y0 + h / 2, 78.0, y0 + h / 2, "verified config",
          lofs=(0, 0), fs=6.2, rot=90)
    arrow(92.0, y0 + h / 2, 93.9, y0 + h / 2)
    arrow(45, y0 - 0.6, 45, 10.4, "syntax error", lofs=(6.5, 0.6))
    arrow(65.2, y0 - 0.6, 65.2, 10.4, "diagnostic list", lofs=(8.0, 0.6))
    arrow(37.0, 5.5, 25.5, 5.5)
    arrow(25.5, 6.0, 25.5, y0 - 0.6, "repair prompt\n(diagnostics appended)",
          lofs=(-12.0, 0))
    fig.savefig(os.path.join(outdir, "fig0_architecture.pdf"),
                bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    print(f"  wrote {os.path.join(outdir, 'fig0_architecture.pdf')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results.json")
    ap.add_argument("--calibration", default="calibration.json")
    ap.add_argument("--scalability", default="scalability.json")
    ap.add_argument("--outdir", default="figs")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    loaded = load_results(args.results)
    if loaded:
        res, present = loaded
        fig_overall(res, present, args.outdir)
        fig_tiers(res, present, args.outdir)
        fig_repair(res, present, args.outdir)
        fig_phase(res, present, args.outdir)
        fig_latency(res, present, args.outdir)
    fig_calibration(args.calibration, args.outdir)
    fig_scalability(args.scalability, args.outdir)
    fig_architecture(args.outdir)


if __name__ == "__main__":
    main()
