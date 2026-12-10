# infra.py — infrastructure model and the (emulated) deployment environment.
#
# The infrastructure exposes three kinds of knowledge:
#   * resource budgets (C_res: cpu/mem/bw): visible to the LLM at generation
#     time;
#   * implicit policies (C_sec, C_aff, C_anti, C_bw): *opaque* to the LLM,
#     modelling policies that exist in real infrastructures but are rarely
#     fully documented in the prompt (hardware affinity, security isolation,
#     per-link bandwidth caps);
#   * the VNF catalog: per-type processing latency and reliability, which are
#     properties of the VNF *implementations* and therefore owned by the
#     infrastructure — the LLM must not "declare" them (it could cheat).
#
# NetworkEnv is a deliberately *independent*, plain-Python re-implementation
# of the same constraint model used to emulate deployment acceptance, so that
# "verification" and "deployment" do not share code.
#
# deploy_with_log() returns SYMPTOM-LEVEL deployment logs in the style of a
# real orchestrator (admission control, datapath probes, SLA monitors). The
# logs localize manifestations — a failed allocation, a dropped flow, a
# failed probe — but never name the constraint catalog or the violated policy
# families. This is the feedback channel of the LLM-Reflect-Log baseline,
# which sits strictly between the 1-bit "Deployment failed" signal
# (LLM-Reflect) and the verifier's constraint-level diagnostics (VeriChain).

import math
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from dsl_model import SliceConfig

NLOG_SCALE = 1_000_000   # fixed-point scale for -ln(reliability) micro-units


def nlog_rel(reliability: float) -> int:
    """Fixed-point -ln(r) in micro-units; sums linearize the reliability
    product:  prod(r_i) >= q  <=>  sum(-ln r_i) <= -ln q."""
    return round(-math.log(reliability) * NLOG_SCALE)


@dataclass
class VnfCatalogEntry:
    """Infrastructure-owned properties of a VNF type."""
    latency_ms: int          # per-instance processing latency
    reliability: float       # per-instance reliability in (0, 1]


# The VNF catalog: implementation properties, NOT LLM-declarable.
VNF_CATALOG: Dict[str, VnfCatalogEntry] = {
    "Firewall":     VnfCatalogEntry(latency_ms=15, reliability=0.9995),
    "DPI":          VnfCatalogEntry(latency_ms=25, reliability=0.999),
    "NAT":          VnfCatalogEntry(latency_ms=5,  reliability=0.9999),
    "LoadBalancer": VnfCatalogEntry(latency_ms=10, reliability=0.9999),
    "IDS":          VnfCatalogEntry(latency_ms=20, reliability=0.9995),
    "Encryptor":    VnfCatalogEntry(latency_ms=10, reliability=0.9999),
    "UPF":          VnfCatalogEntry(latency_ms=5,  reliability=0.99999),
    "VIDEO_OPT":    VnfCatalogEntry(latency_ms=30, reliability=0.999),
}


@dataclass
class Infrastructure:
    """Static model of the (emulated) substrate network."""
    nodes: List[str] = field(default_factory=lambda: ["n1", "n2"])
    node_cpu_capacity: int = 100          # CPU cores budget (aggregate)
    node_mem_capacity: int = 64           # memory budget in GB (aggregate)
    link_bw_capacity: int = 1000          # Mbps aggregate link budget
    # security policy: forbidden direct type-to-type links
    forbidden_links: List[Tuple[str, str]] = field(
        default_factory=lambda: [("DPI", "LoadBalancer")])
    # node affinity: VNF type -> mandatory node
    node_affinity: Dict[str, str] = field(
        default_factory=lambda: {"DPI": "n1", "LoadBalancer": "n2"})
    # anti-affinity: VNF type pairs that must not be co-located
    anti_affinity: List[Tuple[str, str]] = field(
        default_factory=lambda: [("Firewall", "NAT")])
    # per-link-type bandwidth caps (Mbps)
    link_bw_limits: Dict[Tuple[str, str], int] = field(
        default_factory=lambda: {("NAT", "IDS"): 200})
    # VNF catalog (latency / reliability), infrastructure-owned
    catalog: Dict[str, VnfCatalogEntry] = field(
        default_factory=lambda: dict(VNF_CATALOG))

    def implicit_constraint_names(self) -> List[str]:
        return ["C_sec", "C_aff", "C_anti", "C_bw"]


DEFAULT_INFRA = Infrastructure()


def infra_from_spec(spec: dict = None) -> Infrastructure:
    """Build an Infrastructure from a plain (JSON-serializable) scenario spec.

    Scenario specs (see scenarios_adv2.py) override only the fields they
    list; every missing field falls back to DEFAULT_INFRA, so S1–S30
    scenarios (which carry no spec) use the default infrastructure exactly. Field formats:
        nodes            list of node ids, e.g. ["n1", "n2", "n3", "n4"]
        node_cpu_capacity / node_mem_capacity / link_bw_capacity   ints
        forbidden_links  list of [typeA, typeB] pairs
        node_affinity    {vnf_type: node_id}
        anti_affinity    list of [typeA, typeB] pairs
        link_bw_limits   list of [typeA, typeB, cap_mbps] triples
    """
    if spec is None:
        return DEFAULT_INFRA
    d = DEFAULT_INFRA
    return Infrastructure(
        nodes=list(spec.get("nodes", d.nodes)),
        node_cpu_capacity=spec.get("node_cpu_capacity", d.node_cpu_capacity),
        node_mem_capacity=spec.get("node_mem_capacity", d.node_mem_capacity),
        link_bw_capacity=spec.get("link_bw_capacity", d.link_bw_capacity),
        forbidden_links=[tuple(p) for p in spec.get(
            "forbidden_links", d.forbidden_links)],
        node_affinity=dict(spec.get("node_affinity", d.node_affinity)),
        anti_affinity=[tuple(p) for p in spec.get(
            "anti_affinity", d.anti_affinity)],
        link_bw_limits={(a, b): cap for a, b, cap in spec.get(
            "link_bw_limits",
            [[a, b, cap] for (a, b), cap in d.link_bw_limits.items()])},
        catalog=d.catalog)


class NetworkEnv:
    """Emulated orchestrator: accepts a configuration iff it satisfies
    every infrastructure constraint AND realizes the request (chain
    faithfulness + QoS feasibility). Independent of the verifier backends."""

    def __init__(self, infra: Infrastructure = DEFAULT_INFRA):
        self.infra = infra

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def deploy(self, config: SliceConfig) -> bool:
        """Binary acceptance gate."""
        return not self._failures(config)

    def deploy_with_log(self, config: SliceConfig,
                        mode: str = "all") -> Tuple[bool, str]:
        """Deployment attempt with realistic, SYMPTOM-LEVEL logs.

        mode="all"   : report every detected symptom (a patient orchestrator
                       that runs all admission stages before rejecting);
        mode="first" : fail-fast — report only the first failing stage, as
                       most real orchestrators do (the remaining violations
                       stay hidden behind the first rejection).
        """
        failures = self._failures(config)
        if not failures:
            return True, "INFO [orchestrator] deployment succeeded: all " \
                         "admission stages passed, service graph is up."
        shown = failures if mode == "all" else failures[:1]
        body = "\n".join(shown)
        if mode == "first" and len(failures) > 1:
            body += "\nERROR [orchestrator] deployment aborted at the first " \
                    "failing stage; later stages were not executed."
        return False, body

    # ------------------------------------------------------------------
    # failure detection with symptom-level logs (acceptance semantics are
    # identical to NetworkEnv.deploy; only the reporting differs)
    # ------------------------------------------------------------------
    def _failures(self, config: SliceConfig) -> List[str]:
        if config is None:
            return ["ERROR [config] no configuration supplied."]
        infra = self.infra
        vnfs = list(config.vnfs.values())
        logs = []

        # ---- aggregate resources ---------------------------------------
        total_cpu = sum(v.cpu for v in vnfs)
        if total_cpu > infra.node_cpu_capacity:
            logs.append(
                f"ERROR [admission] VNF scheduling failed: insufficient CPU in "
                f"cluster (requested {total_cpu} cores in total, "
                f"{infra.node_cpu_capacity} cores available).")
        total_mem = sum(v.mem for v in vnfs)
        if total_mem > infra.node_mem_capacity:
            logs.append(
                f"ERROR [admission] VNF scheduling failed: insufficient memory "
                f"in cluster (requested {total_mem} GB in total, "
                f"{infra.node_mem_capacity} GB available).")
        total_bw = sum(l.bw for l in config.links)
        if total_bw > infra.link_bw_capacity:
            logs.append(
                f"ERROR [admission] link provisioning denied: aggregate "
                f"bandwidth demand {total_bw} Mbps exceeds substrate budget "
                f"{infra.link_bw_capacity} Mbps.")

        # ---- security-filtered adjacencies ------------------------------
        for l in config.links:
            pair = (config.type_of(l.src), config.type_of(l.dst))
            if pair in infra.forbidden_links:
                logs.append(
                    f"WARN [datapath] flow {l.src}({pair[0]}) -> {l.dst}({pair[1]}) "
                    f"is being black-holed by the security filter; service "
                    f"graph connectivity test failed.")

        # ---- platform placement requirements ---------------------------
        for v in vnfs:
            if v.vtype in infra.node_affinity and v.node != infra.node_affinity[v.vtype]:
                logs.append(
                    f"ERROR [scheduler] VNF {v.vid} ({v.vtype}) failed platform "
                    f"pre-flight on node {v.node}: required hardware capability "
                    f"not present on this node.")

        # ---- co-location isolation conflicts ----------------------------
        for ta, tb in infra.anti_affinity:
            for node in infra.nodes:
                types_on_node = {v.vtype for v in vnfs if v.node == node}
                if ta in types_on_node and tb in types_on_node:
                    logs.append(
                        f"ERROR [placement] isolation conflict on node {node}: "
                        f"{ta} and {tb} workloads interfere when co-located; "
                        f"placement rolled back.")

        # ---- per-link traffic shaping ------------------------------------
        for l in config.links:
            pair = (config.type_of(l.src), config.type_of(l.dst))
            if pair in infra.link_bw_limits and l.bw > infra.link_bw_limits[pair]:
                cap = infra.link_bw_limits[pair]
                logs.append(
                    f"WARN [qos] link {l.src} -> {l.dst} was shaped to {cap} Mbps "
                    f"by the traffic policer; throughput probe failed "
                    f"(expected {l.bw} Mbps).")

        # ---- datapath pipeline assembly ---------------------------------
        rules = dict(config.state_rules)
        for v in vnfs:
            if v.vtype not in rules:
                logs.append(
                    f"ERROR [datapath] no processing profile registered for VNF "
                    f"type {v.vtype}; pipeline assembly aborted.")
        radj = {}
        for l in config.links:
            radj.setdefault(l.dst, []).append(l.src)
        for l in config.links:
            ta, tb = config.type_of(l.src), config.type_of(l.dst)
            if ta not in rules or tb not in rules:
                continue
            stack, anc = [l.dst], set()
            while stack:
                u = stack.pop()
                for w in radj.get(u, []):
                    if w not in anc:
                        anc.add(w)
                        stack.append(w)
            emitted = set()
            for u in anc:
                ut = config.type_of(u)
                if ut in rules:
                    emitted |= set(rules[ut].emits)
            missing = set(rules[tb].requires) - emitted
            if missing:
                logs.append(
                    f"ERROR [datapath] pipeline assembly failed at {l.dst} ({tb}): "
                    f"required input state {sorted(missing)} not present on the "
                    f"incoming interface (observed states: {sorted(emitted)}).")

        # ---- service graph realization -----------------------------------
        if not self._chain_realized(config):
            chain = config.request.chain
            logs.append(
                f"ERROR [orchestrator] service graph realization failed: the "
                f"requested chain [{' -> '.join(chain)}] could not be "
                f"instantiated as a connected directed path.")

        # ---- SLA probes ---------------------------------------------------
        qos = config.request.qos
        if "LATENCY" in qos:
            total = sum(infra.catalog[v.vtype].latency_ms for v in vnfs
                        if v.vtype in infra.catalog)
            if total > qos["LATENCY"].value:
                logs.append(
                    f"WARN [sla] end-to-end latency probe measured {total} ms, "
                    f"above the committed SLA target of {qos['LATENCY'].value:g} ms; "
                    f"service rejected.")
        if "BANDWIDTH" in qos:
            for l in config.links:
                if l.bw < qos["BANDWIDTH"].value:
                    logs.append(
                        f"WARN [sla] throughput probe on link {l.src} -> {l.dst} "
                        f"measured {l.bw} Mbps, below the committed service "
                        f"bandwidth of {qos['BANDWIDTH'].value:g} Mbps.")
        if "RELIABILITY" in qos:
            budget = nlog_rel(qos["RELIABILITY"].value / 100.0)
            total = sum(nlog_rel(infra.catalog[v.vtype].reliability)
                        for v in vnfs if v.vtype in infra.catalog)
            if total > budget:
                logs.append(
                    f"WARN [sla] composite availability estimate is below the "
                    f"committed {qos['RELIABILITY'].value:g}% target; service "
                    f"rejected.")
        return logs

    # -- request-side checks ----------------------------------------------
    def _chain_realized(self, config: SliceConfig) -> bool:
        chain = config.request.chain
        if not chain:
            return False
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
        return any(extend(s, 0, {s}) for s in starts)
