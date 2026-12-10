# test_rule_verifier.py — unit tests (no LLM / no API key needed)
#
# Validates:
#   1. SMT fast path (model evaluation) == SMT reference path (fresh solver
#      per constraint, Prop. 2 verbatim) — verdict and violation labels;
#   2. rule-based checker == SMT verifier on randomized configurations
#      (the LLM-Rule ablation is logically sound);
#   3. the deployment emulator's symptom-level logs appear iff deployment
#      fails, in both "all" and fail-"first" modes;
#   4. count_tracked (K) agrees between the two verifier backends.
#
# Run:  python3 test_rule_verifier.py

import random

from infra import NetworkEnv, DEFAULT_INFRA
from smt_verifier import SMTVerifier
from rule_verifier import RuleVerifier
from run_scalability import random_infra, random_config

PASS, FAIL = 0, 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}")


def labels(viols):
    return sorted(v.label for v in viols)


print("== SMT fast path vs. reference path, and SMT vs. rule checker ==")
smt_def = SMTVerifier(DEFAULT_INFRA)
rule_def = RuleVerifier(DEFAULT_INFRA)

n_cfg = 0
for seed in range(30):
    rng = random.Random(5000 + seed)
    # random configs over the DEFAULT infrastructure (sizes 3..12) plus
    # random infrastructures (sizes 8..40) to vary |N| and the policies
    if seed % 2 == 0:
        infra = DEFAULT_INFRA
        cfg = random_config(rng, infra, rng.randint(3, 12))
    else:
        infra = random_infra(rng, n_nodes=rng.choice([2, 3, 5]))
        cfg = random_config(rng, infra, rng.randint(8, 30))
    smt, rule = SMTVerifier(infra), RuleVerifier(infra)

    sat_fast, v_fast = smt.verify(cfg)
    sat_ref, v_ref = smt.verify_independent(cfg)
    sat_rule, v_rule = rule.verify(cfg)
    n_cfg += 1

    if not (sat_fast == sat_ref == sat_rule):
        check(f"seed {seed}: verdicts agree "
              f"(fast={sat_fast}, ref={sat_ref}, rule={sat_rule})", False)
        continue
    if not (labels(v_fast) == labels(v_ref) == labels(v_rule)):
        check(f"seed {seed}: violation labels agree", False)
        continue
    if not (smt.count_tracked(cfg) == rule.count_tracked(cfg)):
        check(f"seed {seed}: K agrees", False)
        continue
check(f"verdicts + violation labels + K agree on {n_cfg} randomized configs", True)

print("== deployment emulator: symptom-level logs ==")
env = NetworkEnv(DEFAULT_INFRA)

# a violating configuration (affinity: DPI must be on n1)
BAD = """
SLICE Bad {
    REQUEST {
        CHAIN = [DPI, Firewall]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: DPI, cpu=20, mem=12, node=n2
        VNF v2: Firewall, cpu=20, mem=8, node=n2
        LINK v1 -> v2, bw=100
    }
    STATE_FLOW {
        DPI: REQUIRES [RAW] EMITS [INSPECTED]
        Firewall: REQUIRES [INSPECTED] EMITS [CLEANSED]
    }
}
"""
from dsl_model import parse_dsl  # late import to keep the header clean

cfg_bad, err = parse_dsl(BAD)
check("bad config parses", cfg_bad is not None)
ok_all, log_all = env.deploy_with_log(cfg_bad, mode="all")
check("deploy_with_log rejects the violating config", not ok_all)
check("log is symptom-level (mentions the failed pre-flight)",
      "pre-flight" in log_all or "ERROR" in log_all)
check("log never names the constraint catalog",
      "C_aff" not in log_all and "policy requires" not in log_all)
ok_first, log_first = env.deploy_with_log(cfg_bad, mode="first")
check("fail-first mode also rejects", not ok_first)
check("deploy() agrees with deploy_with_log()",
      env.deploy(cfg_bad) == ok_all == ok_first)

GOOD = """
SLICE Good {
    REQUEST {
        CHAIN = [Firewall, NAT]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=10, mem=8, node=n1
        VNF v2: NAT, cpu=5, mem=4, node=n2
        LINK v1 -> v2, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
        NAT: REQUIRES [CLEANSED] EMITS [QOS_TAGGED]
    }
}
"""
cfg_good, _ = parse_dsl(GOOD)
ok_g, log_g = env.deploy_with_log(cfg_good)
check("valid config deploys with a success log", ok_g and "succeeded" in log_g)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(0 if FAIL == 0 else 1)
