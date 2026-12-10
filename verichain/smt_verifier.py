# smt_verifier.py — SMT-based formal verifier (Z3).
#
# The verifier encodes a candidate configuration together with the
# infrastructure constraint model as an SMT formula over linear integer
# arithmetic and propositional constraints:
#
#     Phi(config) = facts(config) ∧ Φ_wf ∧ Φ_res ∧ Φ_sec ∧ Φ_aff ∧ Φ_anti
#                   ∧ Φ_bw ∧ Φ_flow ∧ Φ_faith ∧ Φ_lat ∧ Φ_bwmin ∧ Φ_rel
#
# where facts(config) asserts the concrete attribute values of the
# configuration (cpu, mem, placement, link bandwidth, VNF types), and each
# policy family is asserted under a tracked label. The verdict is SAT
# (deployable) or UNSAT; on UNSAT every violated constraint is enumerated
# (independent per-constraint checks) and translated into a precise
# natural-language diagnostic that states the constraint, the offending
# VNF/link, and the violation magnitude.
#
# v2 changes: Violation / format_diagnostics moved to verifier_base.py;
# implements the VerifierBase interface and exposes count_tracked() (K).

from typing import Dict, List, Set, Tuple

import z3

from dsl_model import SliceConfig
from infra import Infrastructure, DEFAULT_INFRA, nlog_rel
from verifier_base import VerifierBase, Violation

# Stable integer encoding of symbolic sorts.
VNF_TYPES = ["Firewall", "DPI", "NAT", "LoadBalancer", "IDS",
             "Encryptor", "UPF", "VIDEO_OPT"]
TYPE_ID = {t: i for i, t in enumerate(VNF_TYPES)}


class SMTVerifier(VerifierBase):
    name = "smt"

    def __init__(self, infra: Infrastructure = DEFAULT_INFRA):
        super().__init__(infra)

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def verify(self, config: SliceConfig) -> Tuple[bool, List[Violation]]:
        """Fast path: one solver call for the ground facts, then model
        evaluation per tracked constraint. This is exactly the semantics of
        Proposition 2 — the facts fix every variable, so evaluating a
        conjunct under the fact model decides whether it is violated —
        but costs O(1) per constraint instead of one fresh solver call.
        verify_independent() below keeps the literal per-constraint-solver
        reference implementation; the unit tests prove the two agree."""
        tracked = self._encode(config)          # label -> (z3 constraint, message factory)
        facts = self._facts(config)

        solver = z3.Solver()
        solver.add(facts)
        if solver.check() != z3.sat:
            # ground facts are always consistent for parsed configurations
            return False, [Violation(family="C_wf", label="facts",
                                     message="inconsistent ground facts")]
        model = solver.model()

        violations = []
        for label, (phi, make_msg) in tracked.items():
            if z3.is_false(model.eval(phi, model_completion=True)):
                violations.append(Violation(family=label.split("::")[0],
                                            label=label,
                                            message=make_msg()))
        return (len(violations) == 0), violations

    def verify_independent(self, config: SliceConfig) -> Tuple[bool, List[Violation]]:
        """Reference implementation (Proposition 2 verbatim): the overall
        conjunction under tracked labels, then one FRESH solver call per
        tracked constraint against the ground facts. Kept for the unit
        tests that validate the fast path, and for the paper's provenance."""
        tracked = self._encode(config)
        facts = self._facts(config)

        solver = z3.Solver()
        solver.add(facts)
        labels = {}
        for label, (phi, _) in tracked.items():
            p = z3.Bool(label)
            labels[label] = p
            solver.add(z3.Implies(p, phi))
        verdict = solver.check(*labels.values())

        if verdict == z3.sat:
            return True, []

        violations = []
        for label, (phi, make_msg) in tracked.items():
            s_i = z3.Solver()
            s_i.add(facts)
            s_i.add(phi)
            if s_i.check() == z3.unsat:
                violations.append(Violation(family=label.split("::")[0],
                                            label=label,
                                            message=make_msg()))
        return False, violations

    def count_tracked(self, config: SliceConfig) -> int:
        return len(self._encode(config))

    # ------------------------------------------------------------------
    # encoding
    # ------------------------------------------------------------------
    def _facts(self, config: SliceConfig) -> List[z3.ExprRef]:
        """Ground facts asserting the concrete attribute values of config."""
        node_id = {n: i for i, n in enumerate(self.infra.nodes)}
        facts = []
        for vid, v in config.vnfs.items():
            facts.append(z3.Int(f"cpu_{vid}") == v.cpu)
            facts.append(z3.Int(f"mem_{vid}") == v.mem)
            facts.append(z3.Int(f"node_{vid}") == node_id.get(v.node, -1))
            facts.append(z3.Int(f"type_{vid}") == TYPE_ID.get(v.vtype, -1))
        for l in config.links:
            facts.append(z3.Int(f"bw_{l.src}_{l.dst}") == l.bw)
        return facts

    def _encode(self, config: SliceConfig) -> Dict[str, Tuple[z3.ExprRef, callable]]:
        infra = self.infra
        tracked: Dict[str, Tuple[z3.ExprRef, callable]] = {}
        vnfs = list(config.vnfs.values())

        # ---- Φ_wf: referential well-formedness --------------------------
        for l in config.links:
            for ep in (l.src, l.dst):
                if ep not in config.vnfs:
                    def make_msg(l=l, ep=ep):
                        return (f"Well-formedness violation: link {l.src} -> {l.dst} refers to "
                                f"undeclared VNF instance '{ep}'.")
                    tracked[f"C_wf::link::{l.src}->{l.dst}::{ep}"] = (z3.BoolVal(False), make_msg)
        for v in vnfs:
            if v.node not in infra.nodes:
                def make_msg(v=v):
                    return (f"Well-formedness violation: VNF {v.vid} is placed on unknown node "
                            f"'{v.node}'; valid nodes are {infra.nodes}.")
                tracked[f"C_wf::node::{v.vid}"] = (z3.BoolVal(False), make_msg)

        # ---- Φ_res (CPU):  Σ_v cpu(v) ≤ C_cpu --------------------------
        total_cpu = sum(v.cpu for v in vnfs)
        if vnfs:
            tracked["C_res::cpu"] = (
                z3.Sum([self._cpu_var(config, v.vid) for v in vnfs]) <= infra.node_cpu_capacity,
                lambda: (f"Resource violation: total CPU demand is {total_cpu} cores, "
                         f"exceeding the capacity budget of {infra.node_cpu_capacity} cores "
                         f"by {total_cpu - infra.node_cpu_capacity} cores."))

        # ---- Φ_res (MEM):  Σ_v mem(v) ≤ C_mem --------------------------
        total_mem = sum(v.mem for v in vnfs)
        if vnfs:
            tracked["C_res::mem"] = (
                z3.Sum([self._mem_var(config, v.vid) for v in vnfs]) <= infra.node_mem_capacity,
                lambda: (f"Resource violation: total memory demand is {total_mem} GB, "
                         f"exceeding the capacity budget of {infra.node_mem_capacity} GB "
                         f"by {total_mem - infra.node_mem_capacity} GB."))

        # ---- Φ_res (BW):   Σ_l bw(l) ≤ C_bw ---------------------------
        total_bw = sum(l.bw for l in config.links)
        if config.links:
            tracked["C_res::bw"] = (
                z3.Sum([self._bw_var(config, l.src, l.dst) for l in config.links]) <= infra.link_bw_capacity,
                lambda: (f"Bandwidth violation: total bandwidth demand is {total_bw} Mbps, "
                         f"exceeding the link capacity budget of {infra.link_bw_capacity} Mbps "
                         f"by {total_bw - infra.link_bw_capacity} Mbps."))

        # ---- Φ_sec: forbidden direct links -----------------------------
        for l in config.links:
            for fs, fd in infra.forbidden_links:
                def make_msg(l=l, fs=fs, fd=fd):
                    return (f"Security policy violation: direct link from {fs} ({l.src}) "
                            f"to {fd} ({l.dst}) is forbidden.")
                tracked[f"C_sec::{l.src}->{l.dst}::{fs}->{fd}"] = (
                    z3.Not(z3.And(self._type_var(config, l.src) == TYPE_ID.get(fs, -1),
                                  self._type_var(config, l.dst) == TYPE_ID.get(fd, -1))),
                    make_msg)

        # ---- Φ_aff: mandatory placement --------------------------------
        node_id = {n: i for i, n in enumerate(infra.nodes)}
        for v in vnfs:
            if v.vtype in infra.node_affinity:
                req = infra.node_affinity[v.vtype]
                def make_msg(v=v, req=req):
                    return (f"Affinity violation: VNF {v.vid} (type {v.vtype}) is deployed on "
                            f"{v.node}, but the placement policy requires {req}.")
                tracked[f"C_aff::{v.vid}"] = (
                    self._node_var(config, v.vid) == node_id[req], make_msg)

        # ---- Φ_anti: forbidden co-location -----------------------------
        # one constraint per (type pair, node): the *policy* is violated once
        # per node, regardless of how many instances are co-located there.
        for ta, tb in infra.anti_affinity:
            for n in infra.nodes:
                n_id = node_id[n]
                present_a = z3.Or([z3.And(self._type_var(config, v.vid) == TYPE_ID.get(ta, -1),
                                          self._node_var(config, v.vid) == n_id)
                                   for v in vnfs]) if vnfs else z3.BoolVal(False)
                present_b = z3.Or([z3.And(self._type_var(config, v.vid) == TYPE_ID.get(tb, -1),
                                          self._node_var(config, v.vid) == n_id)
                                   for v in vnfs]) if vnfs else z3.BoolVal(False)
                ex_a = next((v.vid for v in vnfs if v.vtype == ta and v.node == n), ta)
                ex_b = next((v.vid for v in vnfs if v.vtype == tb and v.node == n), tb)
                def make_msg(ta=ta, tb=tb, n=n, ex_a=ex_a, ex_b=ex_b):
                    return (f"Anti-affinity violation: {ta} (e.g., {ex_a}) and {tb} "
                            f"(e.g., {ex_b}) are co-located on node {n}, which is forbidden.")
                tracked[f"C_anti::{ta}::{tb}::{n}"] = (
                    z3.Not(z3.And(present_a, present_b)), make_msg)

        # ---- Φ_bw: per-link-type bandwidth caps ------------------------
        for l in config.links:
            pair = (config.type_of(l.src), config.type_of(l.dst))
            if pair in infra.link_bw_limits:
                cap = infra.link_bw_limits[pair]
                def make_msg(l=l, pair=pair, cap=cap):
                    return (f"Link-bandwidth violation: link {l.src} -> {l.dst} "
                            f"({pair[0]} -> {pair[1]}) demands {l.bw} Mbps, exceeding the "
                            f"per-link cap of {cap} Mbps by {l.bw - cap} Mbps.")
                tracked[f"C_bw::{l.src}->{l.dst}"] = (
                    self._bw_var(config, l.src, l.dst) <= cap, make_msg)

        # ---- Φ_flow: state-flow continuity -----------------------------
        tracked.update(self._encode_state_flow(config))

        # ---- request-side families: Φ_faith, Φ_lat, Φ_bwmin, Φ_rel -----
        tracked.update(self._encode_request(config))
        return tracked

    def _encode_request(self, config: SliceConfig):
        """Deployment vs request: chain faithfulness and QoS feasibility,
        using the infrastructure-owned VNF catalog (latency / reliability)."""
        infra = self.infra
        tracked = {}
        vnfs = list(config.vnfs.values())
        req = config.request

        # ---- request well-formedness: QoS operator directions ----------
        expected_op = {"LATENCY": "<=", "BANDWIDTH": ">=", "RELIABILITY": ">="}
        for metric, q in req.qos.items():
            if metric in expected_op and q.op != expected_op[metric]:
                def make_msg(metric=metric, q=q, exp=expected_op[metric]):
                    return (f"Well-formedness violation: QoS requirement {metric} {q.op} "
                            f"{q.value:g} {q.unit} uses the wrong operator; {metric} "
                            f"must use '{exp}'.")
                tracked[f"C_wf::qos::{metric}"] = (z3.BoolVal(False), make_msg)

        # ---- Φ_faith: the requested chain is realized as a path --------
        chain = req.chain
        if chain:
            ok, detail = chain_realized(config)
            def make_msg(chain=chain, detail=detail):
                return (f"Faithfulness violation: the requested chain "
                        f"[{' -> '.join(chain)}] is not realized by the deployment "
                        f"as a directed path ({detail}).")
            tracked["C_faith::chain"] = (z3.BoolVal(ok), make_msg)

        # ---- Φ_lat: Σ_v catalog_latency(τ(v)) ≤ q_lat ------------------
        if "LATENCY" in req.qos:
            q_lat = req.qos["LATENCY"].value
            terms = []
            for v in vnfs:
                terms.append(z3.Sum([z3.If(self._type_var(config, v.vid) == TYPE_ID.get(t, -1),
                                           entry.latency_ms, 0)
                                     for t, entry in infra.catalog.items()]))
            total_lat = sum(infra.catalog[v.vtype].latency_ms for v in vnfs
                            if v.vtype in infra.catalog)
            tracked["C_lat"] = (
                z3.Sum(terms) <= q_lat if terms else z3.BoolVal(True),
                lambda: (f"Latency violation: the deployed chain's catalog processing "
                         f"latency sums to {total_lat} ms, exceeding the requested "
                         f"end-to-end budget of {q_lat:g} ms by "
                         f"{total_lat - q_lat:g} ms."))

        # ---- Φ_bwmin: ∀ links: bw(l) ≥ q_bw ----------------------------
        if "BANDWIDTH" in req.qos:
            q_bw = req.qos["BANDWIDTH"].value
            for l in config.links:
                def make_msg(l=l, q_bw=q_bw):
                    return (f"Bandwidth-provisioning violation: link {l.src} -> {l.dst} "
                            f"is provisioned with {l.bw} Mbps, below the requested "
                            f"service bandwidth of {q_bw:g} Mbps.")
                tracked[f"C_bwmin::{l.src}->{l.dst}"] = (
                    self._bw_var(config, l.src, l.dst) >= q_bw, make_msg)

        # ---- Φ_rel: Σ_v -ln ρ(τ(v)) ≤ -ln(q_rel)  (linearized) ---------
        if "RELIABILITY" in req.qos:
            q = req.qos["RELIABILITY"]
            q_rel = q.value / 100.0 if (q.unit == "%" or q.value > 1.0) else q.value
            budget = nlog_rel(q_rel)
            terms = []
            for v in vnfs:
                terms.append(z3.Sum([z3.If(self._type_var(config, v.vid) == TYPE_ID.get(t, -1),
                                           nlog_rel(entry.reliability), 0)
                                     for t, entry in infra.catalog.items()]))
            total_nlog = sum(nlog_rel(infra.catalog[v.vtype].reliability)
                             for v in vnfs if v.vtype in infra.catalog)
            tracked["C_rel"] = (
                z3.Sum(terms) <= budget if terms else z3.BoolVal(True),
                lambda: (f"Reliability violation: the chain's combined reliability is "
                         f"below the requested {q.value:g}{q.unit or ''} "
                         f"(reliability budget exceeded by "
                         f"{(total_nlog - budget) / 1e6:.6f} in -ln units)."))
        return tracked

    def _encode_state_flow(self, config: SliceConfig):
        """For every link (a, b):  requires(type(b)) ⊆ ⋃_{u ∈ ancestors(b)} emits(type(u))."""
        tracked = {}
        rules = config.state_rules

        # every VNF type used in the topology must declare a state rule
        used_types = {v.vtype for v in config.vnfs.values()}
        for t in sorted(used_types - set(rules)):
            tracked[f"C_flow::undeclared::{t}"] = (
                z3.BoolVal(False),
                lambda t=t: (f"State-flow violation: VNF type {t} is used in the topology "
                             f"but declares no STATE_FLOW rule."))

        ancestors = ancestor_sets(config)

        # one tracked instance per link, unconditionally: the tracked set must
        # depend only on the configuration and the infrastructure, never on
        # *which* constraints happen to be violated (cf. eq:K in the paper).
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

            def make_msg(l=l, tb=tb, missing=missing, avail=avail):
                return (f"State-flow violation: {tb} ({l.dst}) requires tag(s) "
                        f"{sorted(missing)}, but its upstream chain provides only "
                        f"{sorted(avail)}.")
            tracked[f"C_flow::{l.src}->{l.dst}"] = (z3.BoolVal(not missing), make_msg)
        return tracked

    # ------------------------------------------------------------------
    # variable helpers (variables are referenced by name)
    # ------------------------------------------------------------------
    def _cpu_var(self, config, vid):  return z3.Int(f"cpu_{vid}")
    def _mem_var(self, config, vid):  return z3.Int(f"mem_{vid}")
    def _node_var(self, config, vid): return z3.Int(f"node_{vid}")
    def _type_var(self, config, vid): return z3.Int(f"type_{vid}")
    def _bw_var(self, config, a, b):  return z3.Int(f"bw_{a}_{b}")


# ---------------------------------------------------------------------------
# shared graph algorithms (used by both verifier backends and the unit tests)
# ---------------------------------------------------------------------------
def chain_realized(config: SliceConfig) -> Tuple[bool, str]:
    """Check that the requested type chain occurs as a *subsequence* of the
    type sequence of some simple directed path (intermediate VNFs of other
    types are allowed; extra side-chain VNFs are allowed).
    Returns (realized, detail_for_diagnostics)."""
    chain = config.request.chain
    adj: Dict[str, List[str]] = {}
    for l in config.links:
        adj.setdefault(l.src, []).append(l.dst)

    def extend(v, idx, visited):
        if config.type_of(v) == chain[idx]:
            idx += 1
            if idx == len(chain):
                return True
        for w in adj.get(v, []):
            if w not in visited and extend(w, idx, visited | {w}):
                return True
        return False

    starts = [v.vid for v in config.vnfs.values() if v.vtype == chain[0]]
    if any(extend(s, 0, {s}) for s in starts):
        return True, ""
    missing = [t for t in chain
               if not any(v.vtype == t for v in config.vnfs.values())]
    if missing:
        return False, (f"no instance of type {missing[0]} is deployed, "
                       f"but the request requires it")
    return False, ("instances of all requested types exist, but no directed "
                   "path traverses them in the requested order")


def ancestor_sets(config: SliceConfig) -> Dict[str, Set[str]]:
    """ancestors[v] = set of VNF instance ids that can reach v by a directed
    path in the link graph (transitive; cycles included)."""
    adj: Dict[str, List[str]] = {}
    for l in config.links:
        adj.setdefault(l.src, []).append(l.dst)
    ancestors: Dict[str, Set[str]] = {vid: set() for vid in config.vnfs}
    for vid in config.vnfs:
        stack, seen = [vid], set()
        while stack:
            u = stack.pop()
            for w in adj.get(u, []):
                if w not in seen:
                    seen.add(w)
                    stack.append(w)
        for w in seen:                      # `seen` = descendants; invert
            ancestors.setdefault(w, set()).add(vid)
    return ancestors
