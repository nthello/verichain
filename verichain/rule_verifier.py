# rule_verifier.py — rule-based verification gate: a plain-Python checker
# that evaluates the
# SAME eleven constraint families as the SMT verifier and emits the SAME
# per-violation diagnostics, with no solver involved.
#
# Role in the evaluation: the ablation baseline "LLM + rule-based verification
# + precise feedback" (method LLM-Rule). Since the constraint families are
# ground checks over a fully instantiated configuration, a rule checker is
# logically equivalent to the SMT encoding; the ablation isolates the
# contribution of the SMT machinery (declared: none on success rate, at this
# scale) from the contribution of the precise-feedback loop (the actual
# source of VeriChain's gain). The equivalence is enforced by
# test_rule_verifier.py, which cross-checks verdicts and violation families
# against the SMT verifier on randomized configurations.

from typing import List, Set, Tuple

from dsl_model import SliceConfig
from infra import Infrastructure, DEFAULT_INFRA, nlog_rel
from smt_verifier import chain_realized, ancestor_sets
from verifier_base import VerifierBase, Violation


class RuleVerifier(VerifierBase):
    name = "rule"

    def __init__(self, infra: Infrastructure = DEFAULT_INFRA):
        super().__init__(infra)

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def verify(self, config: SliceConfig) -> Tuple[bool, List[Violation]]:
        violations = self._check_all(config)
        return (len(violations) == 0), violations

    def count_tracked(self, config: SliceConfig) -> int:
        # tracked instances are computed independently of satisfaction, so
        # we count them with guard-based enumeration (vacuously-true
        # instances are still tracked, exactly as in the SMT encoding).
        return len(self._enumerate_tracked(config))

    # ------------------------------------------------------------------
    # tracked-instance enumeration: label -> (holds: bool, message: str)
    # ------------------------------------------------------------------
    def _enumerate_tracked(self, config: SliceConfig):
        infra = self.infra
        vnfs = list(config.vnfs.values())
        tracked = {}

        # ---- Φ_wf -------------------------------------------------------
        for l in config.links:
            for ep in (l.src, l.dst):
                if ep not in config.vnfs:
                    tracked[f"C_wf::link::{l.src}->{l.dst}::{ep}"] = (
                        False,
                        f"Well-formedness violation: link {l.src} -> {l.dst} refers to "
                        f"undeclared VNF instance '{ep}'.")
        for v in vnfs:
            if v.node not in infra.nodes:
                tracked[f"C_wf::node::{v.vid}"] = (
                    False,
                    f"Well-formedness violation: VNF {v.vid} is placed on unknown node "
                    f"'{v.node}'; valid nodes are {infra.nodes}.")

        # ---- Φ_res ------------------------------------------------------
        if vnfs:
            total_cpu = sum(v.cpu for v in vnfs)
            tracked["C_res::cpu"] = (
                total_cpu <= infra.node_cpu_capacity,
                f"Resource violation: total CPU demand is {total_cpu} cores, "
                f"exceeding the capacity budget of {infra.node_cpu_capacity} cores "
                f"by {total_cpu - infra.node_cpu_capacity} cores.")
            total_mem = sum(v.mem for v in vnfs)
            tracked["C_res::mem"] = (
                total_mem <= infra.node_mem_capacity,
                f"Resource violation: total memory demand is {total_mem} GB, "
                f"exceeding the capacity budget of {infra.node_mem_capacity} GB "
                f"by {total_mem - infra.node_mem_capacity} GB.")
        if config.links:
            total_bw = sum(l.bw for l in config.links)
            tracked["C_res::bw"] = (
                total_bw <= infra.link_bw_capacity,
                f"Bandwidth violation: total bandwidth demand is {total_bw} Mbps, "
                f"exceeding the link capacity budget of {infra.link_bw_capacity} Mbps "
                f"by {total_bw - infra.link_bw_capacity} Mbps.")

        # ---- Φ_sec ------------------------------------------------------
        for l in config.links:
            for fs, fd in infra.forbidden_links:
                holds = not (config.type_of(l.src) == fs and config.type_of(l.dst) == fd)
                tracked[f"C_sec::{l.src}->{l.dst}::{fs}->{fd}"] = (
                    holds,
                    f"Security policy violation: direct link from {fs} ({l.src}) "
                    f"to {fd} ({l.dst}) is forbidden.")

        # ---- Φ_aff ------------------------------------------------------
        for v in vnfs:
            if v.vtype in infra.node_affinity:
                req = infra.node_affinity[v.vtype]
                tracked[f"C_aff::{v.vid}"] = (
                    v.node == req,
                    f"Affinity violation: VNF {v.vid} (type {v.vtype}) is deployed on "
                    f"{v.node}, but the placement policy requires {req}.")

        # ---- Φ_anti (one instance per type pair and node) ---------------
        for ta, tb in infra.anti_affinity:
            for n in infra.nodes:
                ex_a = next((v.vid for v in vnfs if v.vtype == ta and v.node == n), ta)
                ex_b = next((v.vid for v in vnfs if v.vtype == tb and v.node == n), tb)
                has_a = any(v.vtype == ta and v.node == n for v in vnfs)
                has_b = any(v.vtype == tb and v.node == n for v in vnfs)
                tracked[f"C_anti::{ta}::{tb}::{n}"] = (
                    not (has_a and has_b),
                    f"Anti-affinity violation: {ta} (e.g., {ex_a}) and {tb} "
                    f"(e.g., {ex_b}) are co-located on node {n}, which is forbidden.")

        # ---- Φ_bw -------------------------------------------------------
        for l in config.links:
            pair = (config.type_of(l.src), config.type_of(l.dst))
            if pair in infra.link_bw_limits:
                cap = infra.link_bw_limits[pair]
                tracked[f"C_bw::{l.src}->{l.dst}"] = (
                    l.bw <= cap,
                    f"Link-bandwidth violation: link {l.src} -> {l.dst} "
                    f"({pair[0]} -> {pair[1]}) demands {l.bw} Mbps, exceeding the "
                    f"per-link cap of {cap} Mbps by {l.bw - cap} Mbps.")

        # ---- Φ_flow -----------------------------------------------------
        tracked.update(self._tracked_state_flow(config))

        # ---- request-side families --------------------------------------
        tracked.update(self._tracked_request(config))
        return tracked

    def _tracked_request(self, config: SliceConfig):
        infra = self.infra
        tracked = {}
        vnfs = list(config.vnfs.values())
        req = config.request

        expected_op = {"LATENCY": "<=", "BANDWIDTH": ">=", "RELIABILITY": ">="}
        for metric, q in req.qos.items():
            if metric in expected_op and q.op != expected_op[metric]:
                tracked[f"C_wf::qos::{metric}"] = (
                    False,
                    f"Well-formedness violation: QoS requirement {metric} {q.op} "
                    f"{q.value:g} {q.unit} uses the wrong operator; {metric} "
                    f"must use '{expected_op[metric]}'.")

        chain = req.chain
        if chain:
            ok, detail = chain_realized(config)
            tracked["C_faith::chain"] = (
                ok,
                f"Faithfulness violation: the requested chain "
                f"[{' -> '.join(chain)}] is not realized by the deployment "
                f"as a directed path ({detail}).")

        if "LATENCY" in req.qos:
            q_lat = req.qos["LATENCY"].value
            total_lat = sum(infra.catalog[v.vtype].latency_ms for v in vnfs
                            if v.vtype in infra.catalog)
            tracked["C_lat"] = (
                total_lat <= q_lat,
                f"Latency violation: the deployed chain's catalog processing "
                f"latency sums to {total_lat} ms, exceeding the requested "
                f"end-to-end budget of {q_lat:g} ms by {total_lat - q_lat:g} ms.")

        if "BANDWIDTH" in req.qos:
            q_bw = req.qos["BANDWIDTH"].value
            for l in config.links:
                tracked[f"C_bwmin::{l.src}->{l.dst}"] = (
                    l.bw >= q_bw,
                    f"Bandwidth-provisioning violation: link {l.src} -> {l.dst} "
                    f"is provisioned with {l.bw} Mbps, below the requested "
                    f"service bandwidth of {q_bw:g} Mbps.")

        if "RELIABILITY" in req.qos:
            q = req.qos["RELIABILITY"]
            q_rel = q.value / 100.0 if (q.unit == "%" or q.value > 1.0) else q.value
            budget = nlog_rel(q_rel)
            total_nlog = sum(nlog_rel(infra.catalog[v.vtype].reliability)
                             for v in vnfs if v.vtype in infra.catalog)
            tracked["C_rel"] = (
                total_nlog <= budget,
                f"Reliability violation: the chain's combined reliability is "
                f"below the requested {q.value:g}{q.unit or ''} "
                f"(reliability budget exceeded by "
                f"{(total_nlog - budget) / 1e6:.6f} in -ln units).")
        return tracked

    def _tracked_state_flow(self, config: SliceConfig):
        tracked = {}
        rules = config.state_rules

        used_types = {v.vtype for v in config.vnfs.values()}
        for t in sorted(used_types - set(rules)):
            tracked[f"C_flow::undeclared::{t}"] = (
                False,
                f"State-flow violation: VNF type {t} is used in the topology "
                f"but declares no STATE_FLOW rule.")

        ancestors = ancestor_sets(config)

        for l in config.links:
            ta, tb = config.type_of(l.src), config.type_of(l.dst)
            if tb not in rules or ta not in rules:
                continue
            avail: Set[str] = set()
            for u in ancestors.get(l.dst, set()):
                ut = config.type_of(u)
                if ut in rules:
                    avail |= set(rules[ut].emits)
            missing = set(rules[tb].requires) - avail
            tracked[f"C_flow::{l.src}->{l.dst}"] = (
                len(missing) == 0,
                f"State-flow violation: {tb} ({l.dst}) requires tag(s) "
                f"{sorted(missing)}, but its upstream chain provides only "
                f"{sorted(avail)}.")
        return tracked

    # ------------------------------------------------------------------
    def _check_all(self, config: SliceConfig) -> List[Violation]:
        violations = []
        for label, (holds, message) in self._enumerate_tracked(config).items():
            if not holds:
                violations.append(Violation(family=label.split("::")[0],
                                            label=label, message=message))
        return violations
