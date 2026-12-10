# check_scenarios.py — benchmark design validation (no LLM needed)
#
# Verifies, for every benchmark scenario (core S1–S20, extension S21–S30,
# anti-prior tier S31–S40), that
#   (a) the deterministic template transcription of each intent triggers
#       EXACTLY the designed number of verifier violations
#       (0 for Simple/Medium/Edge; k as designed for Adversarial), evaluated
#       against the scenario's OWN infrastructure (scenarios without an
#       "infra" spec use DEFAULT_INFRA),
#   (b) the infrastructure deploy gate agrees with the design
#       (deploy succeeds iff intended_violations == 0),
#   (c) the SMT verifier and the rule-based checker agree on both the
#       verdict and the violation set (the ablation is logically sound), and
#   (d) for scenarios shipping a "reference_fix" (the S31–S40 anti-prior
#       tier): the hand-written repair parses, verifies SAT under the SMT
#       backend, AND is accepted by the independent deployment emulator —
#       so "the scenario is repairable within its own budgets" is
#       machine-checked, not asserted.
#
# This pins down the benchmark's ground truth independently of any LLM:
# the difficulty tiers are induced by the scenario *design*, not by model
# behaviour. Run:  python3 check_scenarios.py

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scenarios import SCENARIOS
from scenarios_ext import SCENARIOS_EXT
from scenarios_adv2 import SCENARIOS_ADV2
from template import template_translate
from dsl_model import parse_dsl
from smt_verifier import SMTVerifier
from rule_verifier import RuleVerifier
from infra import NetworkEnv, DEFAULT_INFRA, infra_from_spec
from llm_client import dsl_spec_for, DSL_SPEC


def main() -> int:
    all_scenarios = SCENARIOS + SCENARIOS_EXT + SCENARIOS_ADV2
    n_viol_ok = n_deploy_ok = n_equiv_ok = n_fix_ok = n_fix_total = 0

    # Sanity: the prompt builder must be a no-op for the default
    # infrastructure (S1–S30 prompts stay byte-identical after the
    # per-scenario-infrastructure refactor).
    assert dsl_spec_for(None) is DSL_SPEC or dsl_spec_for(None) == DSL_SPEC
    assert dsl_spec_for(DEFAULT_INFRA) == DSL_SPEC, \
        "dsl_spec_for(DEFAULT_INFRA) must reproduce DSL_SPEC verbatim"
    probe = infra_from_spec({"nodes": ["n1", "n2", "n3"],
                             "node_cpu_capacity": 80})
    p = dsl_spec_for(probe)
    assert "n1 | n2 | n3" in p and "total cpu <= 80 cores" in p, \
        "dsl_spec_for must inject per-scenario nodes and budgets"
    assert "n1 | n2 | n3" not in DSL_SPEC, "DSL_SPEC must not be mutated"

    print(f"{'ID':<5} {'tier':<12} {'intended':<9} {'counted':<8} "
          f"{'deploy':<7} {'smt=rule':<9} families")
    for s in all_scenarios:
        infra = infra_from_spec(s.get("infra"))
        smt = SMTVerifier(infra)
        rule = RuleVerifier(infra)
        env = NetworkEnv(infra)

        dsl = template_translate(s["intent"])
        cfg, perr = parse_dsl(dsl)
        assert cfg is not None, f"{s['id']}: template output does not parse: {perr}"

        sat_smt, viols_smt = smt.verify(cfg)
        sat_rule, viols_rule = rule.verify(cfg)
        counted = len(viols_smt)
        fams = ",".join(sorted({v.family for v in viols_smt}))
        deployed = env.deploy(cfg)

        viol_ok = (counted == s["intended_violations"])
        deploy_ok = (deployed == (s["intended_violations"] == 0))
        equiv_ok = (sat_smt == sat_rule
                    and sorted(v.label for v in viols_smt)
                    == sorted(v.label for v in viols_rule))
        n_viol_ok += viol_ok
        n_deploy_ok += deploy_ok
        n_equiv_ok += equiv_ok
        mark = "OK" if (viol_ok and deploy_ok and equiv_ok) else "** MISMATCH **"
        print(f"{s['id']:<5} {s['type']:<12} {s['intended_violations']:<9} "
              f"{counted:<8} {deployed!s:<7} {equiv_ok!s:<9} {fams} {mark}")

        # (d) machine-checked repairability for the anti-prior tier
        if "reference_fix" in s:
            n_fix_total += 1
            fix_cfg, fix_err = parse_dsl(s["reference_fix"])
            fix_ok = False
            if fix_cfg is None:
                print(f"      reference_fix: PARSE FAILURE: {fix_err}")
            else:
                fix_sat, fix_viols = smt.verify(fix_cfg)
                fix_deploy = env.deploy(fix_cfg)
                fix_ok = fix_sat and fix_deploy
                if not fix_ok:
                    detail = "; ".join(v.message for v in fix_viols) \
                        if fix_viols else "(deploy gate rejected)"
                    print(f"      reference_fix: REJECTED: {detail}")
            n_fix_ok += fix_ok
            print(f"      reference_fix: {'VERIFIED (SAT + deploy)' if fix_ok else '** FAILED **'}")

    total = len(all_scenarios)
    print(f"\nviolation counts: {n_viol_ok}/{total} match design; "
          f"deploy outcomes: {n_deploy_ok}/{total} match design; "
          f"smt/rule equivalence: {n_equiv_ok}/{total}; "
          f"reference repairs verified: {n_fix_ok}/{n_fix_total}")
    return 0 if (n_viol_ok == total and n_deploy_ok == total
                 and n_equiv_ok == total and n_fix_ok == n_fix_total) else 1


if __name__ == "__main__":
    sys.exit(main())
