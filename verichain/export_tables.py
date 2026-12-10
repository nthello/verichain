# export_tables.py — generates the LaTeX table bodies (booktabs) for the
# manuscript from results.json / scalability.json. Output: tables_body.tex
#
#   tab:overall     overall performance across all methods
#   tab:tiers       success rate by scenario tier
#   tab:repair      error interception and repair analysis
#   tab:scalability verification-gate scaling
#
# Usage:  python3 export_tables.py [--results results.json]
#                                  [--scalability scalability.json]
#                                  [--out tables_body.tex]

import argparse
import json
import os

METHODS = ["LLM-Raw", "LLM-Schema", "LLM-Reflect", "LLM-Reflect-Log",
           "LLM-Rule", "Template", "VeriChain"]
TIERS = ["Simple", "Medium", "Adversarial", "Edge"]


def overall_table(res, present):
    lines = [
        r"\begin{tabular}{lcccc}", r"\toprule",
        r"Method & Success & Pass@1 & Avg.\ latency (s) & LLM calls \\",
        r"\midrule",
    ]
    for m in present:
        a = res["aggregate"][m]
        name = r"\textbf{VeriChain}" if m == "VeriChain" else m
        lat = "--" if m == "Template" else f"{a['avg_latency']:.2f}"
        lines.append(f"{name} & {a['success_rate']:.1f}\\% & "
                     f"{a['first_pass_rate']:.1f}\\% & {lat} & "
                     f"{a['total_llm_calls']} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def tiers_table(res, present):
    head = " & ".join(["Method"] + TIERS) + r" \\"
    lines = [r"\begin{tabular}{lcccc}", r"\toprule", head, r"\midrule"]
    for m in present:
        name = r"\textbf{VeriChain}" if m == "VeriChain" else m
        cells = " & ".join(
            f"{res['per_type'][m][t]:.0f}\\%" if t in res["per_type"].get(m, {})
            else "--" for t in TIERS)
        lines.append(f"{name} & {cells} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def repair_table(res, present):
    iterative = [m for m in ["LLM-Reflect", "LLM-Reflect-Log", "LLM-Rule",
                             "VeriChain"] if m in present]
    lines = [
        r"\begin{tabular}{lccc}", r"\toprule",
        r"Method & Intercepted & Repaired & Repair rate \\",
        r"\midrule",
    ]
    for m in iterative:
        a = res["aggregate"][m]
        rate = 100.0 * a["repaired"] / a["intercepted"] if a["intercepted"] else 0.0
        name = r"\textbf{VeriChain}" if m == "VeriChain" else m
        lines.append(f"{name} & {a['intercepted']} & {a['repaired']} & "
                     f"{rate:.1f}\\% \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def scalability_table(scal):
    agg = [r for r in scal["aggregate"] if r["sweep"] == "vnf"]
    agg.sort(key=lambda r: r["n_vnfs"])
    lines = [
        r"\begin{tabular}{ccccc}", r"\toprule",
        r"$|V|$ & $|E|$ & $K$ & SMT (ms) & Rule (ms) \\",
        r"\midrule",
    ]
    for r in agg:
        lines.append(f"{r['n_vnfs']} & {r['n_links']:.0f} & {r['K']:.0f} & "
                     f"{r['t_smt_ms_mean']:.1f} & {r['t_rule_ms_mean']:.2f} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results.json")
    ap.add_argument("--scalability", default="scalability.json")
    ap.add_argument("--out", default="tables_body.tex")
    args = ap.parse_args()

    blocks = []
    if os.path.exists(args.results):
        with open(args.results) as f:
            res = json.load(f)
        present = [m for m in METHODS if m in res.get("aggregate", {})]
        blocks += [
            "% tab:overall — overall performance", overall_table(res, present),
            "", "% tab:tiers — success by tier", tiers_table(res, present),
            "", "% tab:repair — interception and repair",
            repair_table(res, present),
        ]
    else:
        print(f"[export_tables] WARNING: {args.results} not found; "
              f"skipping results tables")

    if os.path.exists(args.scalability):
        with open(args.scalability) as f:
            scal = json.load(f)
        blocks += ["", "% tab:scalability — verification-gate scaling (VNF sweep)",
                   scalability_table(scal)]
    else:
        print(f"[export_tables] WARNING: {args.scalability} not found; "
              f"skipping scalability table")

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n\n".join(blocks) + "\n")
    print(f"[export_tables] wrote {args.out}")


if __name__ == "__main__":
    main()
