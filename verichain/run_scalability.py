# run_scalability.py — scalability of the verification gate.
# No LLM involved: we generate random
# infrastructures and random configurations of increasing size and measure
# wall-clock verification time for both backends (SMT and rule-based),
# together with K, the number of tracked constraint instances.
#
# Two sweeps:
#   A) VNF scaling:   |V| in {5,...,100}, |N| = 10, policy counts fixed
#   B) node scaling:  |N| in {2,...,50},  |V| = 40 (exercises the
#                     |N| x |Fanti| term of the K bound)
#
# Output: scalability.json (+ scalability.csv for the paper table).
# Figures are produced by plot_figures.py from scalability.json.
#
# Usage:  python3 run_scalability.py [--reps 5] [--out scalability.json]

import argparse
import csv
import json
import random
import statistics
import time

from dsl_model import (SliceConfig, Request, QosRequirement, VnfInstance,
                       Link, StateRule)
from infra import Infrastructure, VNF_CATALOG
from smt_verifier import SMTVerifier, VNF_TYPES
from rule_verifier import RuleVerifier

VNF_SIZES = [5, 10, 20, 40, 60, 80, 100]
NODE_SIZES = [2, 5, 10, 25, 50]
TIMING_REPEATS = 3          # per configuration; we report the mean


def random_infra(rng: random.Random, n_nodes: int,
                 scale_cpu: int = 20, scale_bw: int = 100) -> Infrastructure:
    """Random infrastructure with fixed policy counts (|Fsec|=3, |A|=4,
    |Fanti|=3, |L|=3) so that the K bound's growth is driven by |V|, |E|
    and |N| only."""
    nodes = [f"n{i+1}" for i in range(n_nodes)]
    pairs = [(a, b) for a in VNF_TYPES for b in VNF_TYPES if a != b]
    forbidden = rng.sample(pairs, 3)
    affinity_types = rng.sample(VNF_TYPES, 4)
    affinity = {t: rng.choice(nodes) for t in affinity_types}
    anti = rng.sample(pairs, 3)
    caps = {p: rng.choice([100, 200, 500]) for p in rng.sample(pairs, 3)}
    return Infrastructure(
        nodes=nodes,
        node_cpu_capacity=scale_cpu * 100,
        node_mem_capacity=64 * 10,
        link_bw_capacity=scale_bw * 100,
        forbidden_links=forbidden,
        node_affinity=affinity,
        anti_affinity=anti,
        link_bw_limits=caps,
        catalog=dict(VNF_CATALOG),
    )


def random_config(rng: random.Random, infra: Infrastructure,
                  n_vnfs: int) -> SliceConfig:
    """Random syntactically-valid configuration: a main chain realizing the
    request plus extra side links (dense enough to exercise |E|-scaling)."""
    cfg = SliceConfig(name="ScaleTest")
    chain_len = max(2, int(0.6 * n_vnfs))

    for i in range(1, n_vnfs + 1):
        cfg.vnfs[f"v{i}"] = VnfInstance(
            vid=f"v{i}", vtype=rng.choice(VNF_TYPES),
            cpu=rng.randint(1, 20), mem=rng.randint(1, 8),
            node=rng.choice(infra.nodes))

    seen = set()
    links = []
    for i in range(1, chain_len):                       # main path
        links.append(Link(src=f"v{i}", dst=f"v{i+1}",
                          bw=rng.randint(50, 300)))
        seen.add((f"v{i}", f"v{i+1}"))
    n_extra = int(0.35 * n_vnfs)                        # extra side links
    while n_extra > 0:
        a, b = f"v{rng.randint(1, n_vnfs)}", f"v{rng.randint(1, n_vnfs)}"
        if a != b and (a, b) not in seen:
            seen.add((a, b))
            links.append(Link(src=a, dst=b, bw=rng.randint(50, 300)))
            n_extra -= 1
    cfg.links = links

    used = {v.vtype for v in cfg.vnfs.values()}
    cfg.state_rules = {t: StateRule(vtype=t, requires=["RAW"], emits=["RAW"])
                       for t in used}
    cfg.request = Request(
        chain=[cfg.vnfs[f"v{i}"].vtype for i in range(1, chain_len + 1)],
        qos={
            "LATENCY": QosRequirement("LATENCY", "<=", 100.0 * n_vnfs, "ms"),
            "BANDWIDTH": QosRequirement("BANDWIDTH", ">=", 1.0, "Mbps"),
            "RELIABILITY": QosRequirement("RELIABILITY", ">=", 90.0, "%"),
        })
    return cfg


def time_verify(verifier, cfg, repeats=TIMING_REPEATS) -> float:
    """Mean wall-clock verification time in milliseconds."""
    samples = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        verifier.verify(cfg)
        samples.append((time.perf_counter() - t0) * 1000.0)
    return statistics.mean(samples)


def run_sweep(label, configs_with_infra):
    rows = []
    for n_vnfs, n_nodes, infra, cfg in configs_with_infra:
        smt = SMTVerifier(infra)
        rule = RuleVerifier(infra)
        k = smt.count_tracked(cfg)
        t_smt = time_verify(smt, cfg)
        t_rule = time_verify(rule, cfg)
        rows.append({
            "sweep": label, "n_vnfs": n_vnfs, "n_nodes": n_nodes,
            "n_links": len(cfg.links), "K": k,
            "t_smt_ms": round(t_smt, 3), "t_rule_ms": round(t_rule, 3),
        })
        print(f"  [{label}] |V|={n_vnfs:<4} |N|={n_nodes:<3} |E|={len(cfg.links):<4} "
              f"K={k:<5} smt={t_smt:8.2f} ms   rule={t_rule:7.2f} ms", flush=True)
    return rows


def aggregate_rows(rows):
    """Mean/std per (sweep, n_vnfs, n_nodes) over the random repetitions."""
    groups = {}
    for r in rows:
        groups.setdefault((r["sweep"], r["n_vnfs"], r["n_nodes"]), []).append(r)
    agg = []
    for (sweep, nv, nn), rs in sorted(groups.items()):
        agg.append({
            "sweep": sweep, "n_vnfs": nv, "n_nodes": nn,
            "n_links": round(statistics.mean(r["n_links"] for r in rs), 1),
            "K": round(statistics.mean(r["K"] for r in rs), 1),
            "t_smt_ms_mean": round(statistics.mean(r["t_smt_ms"] for r in rs), 3),
            "t_smt_ms_std": round(statistics.stdev(r["t_smt_ms"] for r in rs)
                                  if len(rs) > 1 else 0.0, 3),
            "t_rule_ms_mean": round(statistics.mean(r["t_rule_ms"] for r in rs), 3),
            "t_rule_ms_std": round(statistics.stdev(r["t_rule_ms"] for r in rs)
                                   if len(rs) > 1 else 0.0, 3),
        })
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5,
                    help="random configurations per size point")
    ap.add_argument("--out", type=str, default="scalability.json")
    args = ap.parse_args()

    rows = []

    print("Sweep A: VNF scaling (|N| = 10, fixed policy counts)")
    for nv in VNF_SIZES:
        batch = []
        for rep in range(args.reps):
            rng = random.Random(10_000 + 1000 * nv + rep)
            infra = random_infra(rng, n_nodes=10)
            cfg = random_config(rng, infra, nv)
            batch.append((nv, 10, infra, cfg))
        rows.extend(run_sweep("vnf", batch))

    print("Sweep B: node scaling (|V| = 40, fixed policy counts)")
    for nn in NODE_SIZES:
        batch = []
        for rep in range(args.reps):
            rng = random.Random(20_000 + 1000 * nn + rep)
            infra = random_infra(rng, n_nodes=nn)
            cfg = random_config(rng, infra, 40)
            batch.append((40, nn, infra, cfg))
        rows.extend(run_sweep("node", batch))

    agg = aggregate_rows(rows)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"reps": args.reps, "rows": rows, "aggregate": agg}, f, indent=1)

    csv_path = args.out.replace(".json", ".csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(agg[0].keys()))
        w.writeheader()
        w.writerows(agg)

    print(f"\nWrote {args.out} and {csv_path}")


if __name__ == "__main__":
    main()
