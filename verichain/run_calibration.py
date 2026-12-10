# run_calibration.py — calibration of the repair-success model (Section V-C)
# against the measured data, in two ways:
#
#   (1) DIRECT estimate (needs v2 results with per-round records): p is the
#       per-round probability that the LLM eliminates a single targeted
#       violation, measured from rounds with exactly one violation where the
#       next round verifies clean.
#   (2) CURVE fit (works with aggregate-only results too): fit p_hat by
#       least squares
#       between the model's prediction  P(k) = 1 - (1 - p^k)^M  and the
#       observed per-k repair rates of VeriChain; then evaluate the SAME
#       p_hat in the vague-feedback prediction  1 - (1 - p^k/C(K,k))^M  and
#       compare against LLM-Reflect's observed per-k repair rates.
#
# Output: calibration.json with p_hat, observed rates, predictions, and the
# per-scenario tracked-set sizes K used in the binomial coefficients.
# The figure is produced by plot_figures.py.
#
# Usage:  python3 run_calibration.py [--results results.json] [--out calibration.json]

import argparse
import json
import math
import os

from scenarios import SCENARIOS
from scenarios_ext import SCENARIOS_EXT
from scenarios_adv2 import SCENARIOS_ADV2
from template import template_translate
from dsl_model import parse_dsl
from smt_verifier import SMTVerifier
from infra import infra_from_spec

ALL_SCENARIOS = {s["id"]: s
                 for s in SCENARIOS + SCENARIOS_EXT + SCENARIOS_ADV2}
ADVERSARIAL = [s for s in SCENARIOS + SCENARIOS_EXT + SCENARIOS_ADV2
               if s["type"] == "Adversarial"]
K_VALUES = sorted({s["intended_violations"] for s in ADVERSARIAL})


def per_scenario_K():
    """Tracked-set size K per adversarial scenario, computed from the
    deterministic template transcription (the same object the benchmark
    validation harness uses as ground truth), under each scenario's OWN
    infrastructure (the tracked-set size depends on the infrastructure,
    e.g. one C_anti instance per type pair per node)."""
    out = {}
    for s in ADVERSARIAL:
        verifier = SMTVerifier(infra_from_spec(s.get("infra")))
        cfg, err = parse_dsl(template_translate(s["intent"]))
        if cfg is None:
            raise RuntimeError(f"S{s['id']}: template output does not parse: {err}")
        out[s["id"]] = verifier.count_tracked(cfg)
    return out


def observed_repair_rates(results, method):
    """Observed repair rate per designed k: repaired / intercepted among
    adversarial runs of `method`. Returns {k: (rate, n_intercepted)}."""
    if method not in results.get("raw", {}):
        return {}
    per_k = {}
    for entry in results["raw"][method]:
        sid = entry["id"]
        if sid not in ALL_SCENARIOS or ALL_SCENARIOS[sid]["type"] != "Adversarial":
            continue
        k = ALL_SCENARIOS[sid]["intended_violations"]
        inter = sum(1 for r in entry["runs"] if r["intercepted"])
        rep = sum(1 for r in entry["runs"] if r["repaired"])
        a, b = per_k.get(k, (0, 0))
        per_k[k] = (a + rep, b + inter)
    return {k: (rep / inter if inter else None, inter)
            for k, (rep, inter) in sorted(per_k.items())}


def direct_p_hat(results, method="VeriChain"):
    """Direct per-round estimate of p from v2 per-round records: among
    verification rounds with exactly 1 violation, the fraction whose next
    round verifies clean. Returns None if no round data is available."""
    if method not in results.get("raw", {}):
        return None
    hits = total = 0
    for entry in results["raw"][method]:
        for r in entry["runs"]:
            rounds = r.get("rounds") or []
            for i, rd in enumerate(rounds):
                if (rd.get("stage") == "verify" and rd.get("n_violations") == 1
                        and i + 1 < len(rounds)):
                    total += 1
                    nxt = rounds[i + 1]
                    if nxt.get("stage") == "verify" and nxt.get("ok"):
                        hits += 1
    return (hits / total, hits, total) if total else None


def model_precise(p, k, M):
    return 1.0 - (1.0 - p ** k) ** M


def model_vague(p, k, K, M):
    denom = math.comb(K, k)
    return 1.0 - (1.0 - p ** k / denom) ** M


def fit_p_hat(observed, M):
    """Least-squares fit of p over the precise-feedback model."""
    best_p, best_sse = None, float("inf")
    for i in range(500, 1001):
        p = i / 1000.0
        sse = sum((model_precise(p, k, M) - rate) ** 2
                  for k, (rate, n) in observed.items() if rate is not None)
        if sse < best_sse:
            best_p, best_sse = p, sse
    return best_p, best_sse


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=str, default="results.json")
    ap.add_argument("--out", type=str, default="calibration.json")
    args = ap.parse_args()

    if not os.path.exists(args.results):
        raise SystemExit(f"{args.results} not found; run run_evaluation.py first.")
    with open(args.results) as f:
        results = json.load(f)
    M = results.get("config", {}).get("max_repairs", 3)

    K_per_scenario = per_scenario_K()
    print("Per-scenario tracked-set size K:")
    for sid, K in sorted(K_per_scenario.items()):
        print(f"  S{sid:<3} k={ALL_SCENARIOS[sid]['intended_violations']}  K={K}")

    obs_precise = observed_repair_rates(results, "VeriChain")
    obs_vague = observed_repair_rates(results, "LLM-Reflect")
    obs_logs = observed_repair_rates(results, "LLM-Reflect-Log")

    direct = direct_p_hat(results)
    p_hat, sse = fit_p_hat(obs_precise, M)

    print(f"\nObserved repair rates (repaired/intercepted) per designed k:")
    print(f"  {'k':<3} {'VeriChain':<18} {'LLM-Reflect':<18} {'LLM-Reflect-Log':<18}")
    for k in K_VALUES:
        def fmt(obs):
            if k not in obs or obs[k][0] is None:
                return "n/a"
            return f"{100*obs[k][0]:5.1f}% (n={obs[k][1]})"
        print(f"  {k:<3} {fmt(obs_precise):<18} {fmt(obs_vague):<18} {fmt(obs_logs):<18}")

    print(f"\nCurve-fitted p_hat = {p_hat:.3f} (SSE = {sse:.4f}, M = {M})")
    if direct:
        print(f"Direct per-round estimate p_hat = {direct[0]:.3f} "
              f"({direct[1]}/{direct[2]} single-violation rounds fixed next round)")
    else:
        print("Direct per-round estimate: unavailable "
              "(results file has no per-round records; re-run with v2 runner).")

    # predictions with the fitted p_hat
    pred = {"precise": {}, "vague": {}}
    for k in K_VALUES:
        pred["precise"][k] = model_precise(p_hat, k, M)
        ks = [K_per_scenario[s["id"]] for s in ADVERSARIAL
              if s["intended_violations"] == k]
        pred["vague"][k] = (sum(model_vague(p_hat, k, K, M) for K in ks) / len(ks)
                            if ks else None)

    out = {
        "M": M, "p_hat_curve": p_hat, "p_hat_curve_sse": sse,
        "p_hat_direct": ({"p": direct[0], "hits": direct[1], "total": direct[2]}
                         if direct else None),
        "K_per_scenario": K_per_scenario,
        "observed": {"VeriChain": {k: v[0] for k, v in obs_precise.items()},
                     "LLM-Reflect": {k: v[0] for k, v in obs_vague.items()},
                     "LLM-Reflect-Log": {k: v[0] for k, v in obs_logs.items()}},
        "observed_n": {"VeriChain": {k: v[1] for k, v in obs_precise.items()},
                       "LLM-Reflect": {k: v[1] for k, v in obs_vague.items()},
                       "LLM-Reflect-Log": {k: v[1] for k, v in obs_logs.items()}},
        "predicted": pred,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
