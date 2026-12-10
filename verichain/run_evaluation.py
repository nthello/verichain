# run_evaluation.py — benchmark runner: executes scenarios x methods for
# N_RUNS independent repetitions and stores everything in results.json.
#
# Usage:
#   export DASHSCOPE_API_KEY="sk-..."
#   python3 run_evaluation.py [--runs 5] [--model deepseek-v4.1-flash-1017]
#                             [--out results.json]
#                             [--scenario-set core|ext|adv2|all] [--methods a,b,c]
#                             [--log-mode all|first]
#
# Scenario sets: core = S1–S20, ext = S21–S30 (k-dense extension),
# adv2 = S31–S40 (anti-prior tier, per-scenario infrastructure), all = S1–S40.
#
# Checkpointing / resume: results are saved to --out after EVERY
# (scenario, method) cell, so a crash, network outage or host standby never
# loses more than the cell in flight. Simply re-run the same command:
# completed cells (with the same --runs) are skipped automatically. Delete
# --out first if you want a fresh run from scratch.
#
# Cost-control examples:
#   # only selected methods on the full benchmark:
#   python3 run_evaluation.py --methods LLM-Reflect-Log,LLM-Rule --scenario-set all
#   # only the k-dense extension for the calibration analysis:
#   python3 run_evaluation.py --scenario-set ext --methods LLM-Reflect,LLM-Reflect-Log,VeriChain

import argparse
import json
import os
import statistics
import time

from scenarios import SCENARIOS, TIER_ORDER
from scenarios_ext import SCENARIOS_EXT
from scenarios_adv2 import SCENARIOS_ADV2
from infra import infra_from_spec
from methods import METHODS, MethodRunner, MAX_REPAIRS
from llm_client import LLMClient, DEFAULT_MODEL

LOG_PATH = "run_evaluation.log"

SCENARIO_SETS = {"core": SCENARIOS, "ext": SCENARIOS_EXT,
                 "adv2": SCENARIOS_ADV2,
                 "all": SCENARIOS + SCENARIOS_EXT + SCENARIOS_ADV2}


def log(msg=""):
    """Progress output that can never crash the run (Windows/PyCharm consoles
    can raise OSError after standby; everything is also appended to LOG_PATH)."""
    try:
        print(msg, flush=True)
    except OSError:
        pass
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except OSError:
        pass


def aggregate(raw):
    """raw[method] = list of per-scenario dicts with a 'runs' list."""
    agg = {}
    for m, scenarios in raw.items():
        flat = [run for s in scenarios for run in s["runs"]]
        n = len(flat)
        if n == 0:  # method not started yet (partial checkpoint)
            continue
        succ = [1.0 if r["success"] else 0.0 for r in flat]
        agg[m] = {
            "success_rate": 100.0 * sum(succ) / n,
            "first_pass_rate": 100.0 * sum(1 for r in flat if r["first_pass"]) / n,
            "avg_latency": statistics.mean(r["latency"] for r in flat),
            "total_llm_calls": sum(r["llm_calls"] for r in flat),
            "intercepted": sum(1 for r in flat if r["intercepted"]),
            "repaired": sum(1 for r in flat if r["repaired"]),
            "avg_repairs_used": statistics.mean(r["repairs_used"] for r in flat),
            "syntax_errors": sum(r["syntax_errors"] for r in flat),
        }
    return agg


def per_type(raw):
    out = {}
    for m, scenarios in raw.items():
        out[m] = {}
        for tier in TIER_ORDER:
            runs = [run for s in scenarios if s["type"] == tier for run in s["runs"]]
            if runs:
                out[m][tier] = 100.0 * sum(1 for r in runs if r["success"]) / len(runs)
    return out


def save_checkpoint(path, raw, args, t_start):
    """Write the full results structure for whatever is complete so far."""
    out = {
        "config": {
            "model": args.model or os.environ.get("VERICHAIN_MODEL", DEFAULT_MODEL),
            "n_runs": args.runs,
            "max_repairs": MAX_REPAIRS,
            "log_mode": args.log_mode,
            "wall_clock_s": round(time.time() - t_start, 1),
        },
        "aggregate": aggregate(raw),
        "per_type": per_type(raw),
        "raw": raw,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5,
                    help="independent repetitions per (scenario, method)")
    ap.add_argument("--model", type=str, default=None)
    ap.add_argument("--out", type=str, default="results.json")
    ap.add_argument("--scenario-set", choices=list(SCENARIO_SETS), default="all")
    ap.add_argument("--methods", type=str, default=None,
                    help="comma-separated subset of methods (default: all)")
    ap.add_argument("--log-mode", choices=["all", "first"], default="all",
                    help="deployment-log verbosity for LLM-Reflect-Log: "
                         "'all' symptoms or fail-'first' (default: all)")
    args = ap.parse_args()

    scenarios = SCENARIO_SETS[args.scenario_set]
    methods = args.methods.split(",") if args.methods else METHODS
    for m in methods:
        assert m in METHODS, f"unknown method {m}"

    raw = {m: [] for m in methods}
    t_start = time.time()

    # ---- resume: load completed cells from a previous partial run ----
    if os.path.exists(args.out):
        try:
            with open(args.out) as f:
                prev = json.load(f)
            if prev.get("config", {}).get("n_runs") == args.runs and prev.get("raw"):
                for m in methods:
                    if m in prev["raw"]:
                        raw[m] = prev["raw"][m]
                log(f"[resume] loaded checkpoint {args.out}; "
                    f"completed cells are skipped. Delete the file for a fresh run.")
        except (json.JSONDecodeError, KeyError):
            log(f"[resume] WARNING: {args.out} unreadable; starting fresh.")

    done_cells = {(m, e["id"]) for m in methods for e in raw[m]
                  if len(e["runs"]) >= args.runs}

    for scenario in scenarios:
        log(f"\n=== Scenario S{scenario['id']} [{scenario['type']}] "
            f"(intended violations: {scenario['intended_violations']}) ===")
        log(f"    {scenario['intent']}")
        # Per-scenario infrastructure (S31–S40 anti-prior tier; S1–S30 carry
        # no spec and use DEFAULT_INFRA). The runner discloses exactly these
        # budgets/nodes to the LLM and verifies/deploys against the same
        # infrastructure, so the three never diverge.
        infra = infra_from_spec(scenario.get("infra"))
        if scenario.get("infra"):
            log(f"    [infra] nodes={infra.nodes} budgets="
                f"{infra.node_cpu_capacity}cpu/{infra.node_mem_capacity}GB/"
                f"{infra.link_bw_capacity}Mbps aff={infra.node_affinity} "
                f"forbid={infra.forbidden_links} anti={infra.anti_affinity} "
                f"caps={infra.link_bw_limits}")
        for m in methods:
            if (m, scenario["id"]) in done_cells:
                entry = next(e for e in raw[m] if e["id"] == scenario["id"])
                ok = sum(1 for x in entry["runs"] if x["success"])
                log(f"    {m:<15} {ok}/{args.runs} runs passed  [resumed, skipped]")
                continue
            entry = {"id": scenario["id"], "type": scenario["type"],
                     "infra": scenario.get("infra"), "runs": []}
            for _ in range(args.runs):
                llm = LLMClient(model=args.model) if m != "Template" else None
                runner = MethodRunner(m, llm=llm, max_repairs=MAX_REPAIRS,
                                      infra=infra, log_mode=args.log_mode)
                r = runner.run(scenario["intent"])
                entry["runs"].append({
                    "success": r.success, "first_pass": r.first_pass,
                    "intercepted": r.intercepted, "repaired": r.repaired,
                    "repairs_used": r.repairs_used, "llm_calls": r.llm_calls,
                    "latency": round(r.latency, 3),
                    "syntax_errors": r.syntax_errors,
                    "n_violations_first": r.n_violations_first,
                    "violation_families": r.violation_families,
                    "gate_pass": r.gate_pass, "deploy_ok": r.deploy_ok,
                    "rounds": r.rounds,
                })
            ok = sum(1 for x in entry["runs"] if x["success"])
            raw[m].append(entry)
            save_checkpoint(args.out, raw, args, t_start)  # crash-safe: data FIRST
            log(f"    {m:<15} {ok}/{args.runs} runs passed")

    out = save_checkpoint(args.out, raw, args, t_start)

    log("\n================ SUMMARY ================")
    log(f"{'Method':<16} {'Success':>8} {'FirstPass':>10} {'AvgLat(s)':>10} {'Calls':>6}")
    for m in methods:
        a = out["aggregate"][m]
        log(f"{m:<16} {a['success_rate']:>7.1f}% {a['first_pass_rate']:>9.1f}% "
            f"{a['avg_latency']:>9.2f} {a['total_llm_calls']:>6}")
    log(f"\nResults written to {args.out}")


if __name__ == "__main__":
    main()
