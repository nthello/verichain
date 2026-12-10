# run_gate_benchmark.py — benchmark-scale verification-gate timing for the
# solver-ablation table.
#
# For each of the 40 benchmark scenarios, the deterministic template
# transcription is parsed once; each backend then verifies the resulting
# configuration REPS times (warm), and the per-call mean is averaged over
# scenarios. Both verifiers are exercised under each scenario's OWN
# infrastructure (default infra for S1–S30, per-scenario infra for
# S31–S40), matching exactly what the repair loop does in production.
#
# Output: gate_benchmark.json with per-backend mean/median per-call times
# (milliseconds) and the per-scenario breakdown. No LLM and no API
# credentials are required.
#
# Usage:  python3 run_gate_benchmark.py [--reps 50] [--out gate_benchmark.json]

import argparse
import json
import statistics
import time

from template import template_translate
from dsl_model import parse_dsl
from infra import infra_from_spec
from smt_verifier import SMTVerifier
from rule_verifier import RuleVerifier
from scenarios import SCENARIOS
from scenarios_ext import SCENARIOS_EXT
from scenarios_adv2 import SCENARIOS_ADV2

ALL_SCENARIOS = list(SCENARIOS) + list(SCENARIOS_EXT) + list(SCENARIOS_ADV2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=50)
    ap.add_argument("--out", default="gate_benchmark.json")
    args = ap.parse_args()

    per_scenario = []
    t_smt_all, t_rule_all = [], []
    for s in ALL_SCENARIOS:
        dsl = template_translate(s["intent"])
        cfg, err = parse_dsl(dsl)
        assert cfg is not None, f"S{s['id']}: template config does not parse: {err}"
        infra = infra_from_spec(s.get("infra"))
        smt = SMTVerifier(infra)
        rule = RuleVerifier(infra)
        smt.verify(cfg)   # warm-up (builder caches, ANTLR structures, etc.)
        rule.verify(cfg)

        t0 = time.perf_counter()
        for _ in range(args.reps):
            smt.verify(cfg)
        t_smt = (time.perf_counter() - t0) / args.reps * 1000.0

        t0 = time.perf_counter()
        for _ in range(args.reps):
            rule.verify(cfg)
        t_rule = (time.perf_counter() - t0) / args.reps * 1000.0

        per_scenario.append({"id": s["id"], "t_smt_ms": t_smt,
                             "t_rule_ms": t_rule})
        t_smt_all.append(t_smt)
        t_rule_all.append(t_rule)

    out = {
        "reps": args.reps,
        "n_scenarios": len(ALL_SCENARIOS),
        "smt_ms_mean": statistics.mean(t_smt_all),
        "smt_ms_median": statistics.median(t_smt_all),
        "rule_ms_mean": statistics.mean(t_rule_all),
        "rule_ms_median": statistics.median(t_rule_all),
        "per_scenario": per_scenario,
    }
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
    print(f"scenarios: {len(ALL_SCENARIOS)}, reps per scenario: {args.reps}")
    print(f"SMT  per call: mean {out['smt_ms_mean']:.3f} ms, "
          f"median {out['smt_ms_median']:.3f} ms")
    print(f"Rule per call: mean {out['rule_ms_mean']:.4f} ms, "
          f"median {out['rule_ms_median']:.4f} ms")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
