# scenarios_adv2.py — anti-prior adversarial scenarios S31–S40.
#
# Motivation: on the S11–S30 benchmark, run with a 2026 model generation
# (DeepSeek-V4.1-Flash), the vague-feedback phase transition does NOT
# reproduce — LLM-Reflect repairs even the k=5 scenarios. Analysis of the
# benchmark design identifies two compounding causes:
#   (1) the substrate has only |N|=2 nodes, so placement guessing under vague
#       feedback is a coin flip (effective hypothesis space is tiny even when
#       the tracked set K is large);
#   (2) the four implicit policies (DPI pinned to n1, DPI->LoadBalancer
#       forbidden, Firewall/NAT anti-affinity, NAT->IDS bandwidth cap) match
#       textbook SFC folklore, so they fall inside the prior of a modern LLM —
#       Proposition 5's "informed prior" regime, where the constant in front
#       of the combinatorial factor shifts the transition out of the measured
#       k range.
# This tier re-enters the prior-defeated regime by construction:
#   * every scenario carries its OWN infrastructure ("infra" spec, applied via
#     infra.infra_from_spec) with |N| in {4,5,6} nodes, so blind placement
#     guesses succeed with probability <= 1/3 per attempt;
#   * every implicit policy is COUNTER-STEREOTYPICAL: it contradicts the
#     placement/adjacency an LLM would propose from domain folklore (e.g. DPI
#     pinned to n3, Firewall->NAT as a forbidden adjacency, DPI/IDS forbidden
#     co-location, bandwidth caps on normally-uncongested link classes);
#   * the policies remain operator-defensible: hardware-licensing pins,
#     accelerator-equipped nodes, isolation and policer contracts;
#   * the resource budgets disclosed in the LLM prompt track each scenario's
#     own infrastructure (llm_client.dsl_spec_for), so the only information
#     asymmetry is the implicit policy set — exactly the variable the paper's
#     feedback-ladder argument is about.
#
# Design rules (identical to S1–S30, machine-checked by check_scenarios.py):
#   * the deterministic template transcription of each intent triggers EXACTLY
#     the designed number k of verifier violations (k = 1..5, two scenarios
#     per k), under the scenario's own infrastructure;
#   * every scenario remains repairable within its own budgets: a hand-written
#     reference repair ("reference_fix") is shipped with each scenario and the
#     harness verifies that it parses, verifies SAT under the SMT backend, and
#     is accepted by the independent deployment emulator. Feasibility is thus
#     machine-checked, not asserted.
#
# Violation design (verified 40/40 by check_scenarios.py):
#   S31 k=1: C_aff (DPI pinned to n3, intent says n2; |N|=4)
#   S32 k=1: C_sec (Firewall->NAT direct link forbidden; |N|=4)
#   S33 k=2: C_aff (UPF pinned to n2) + C_bw (LB->UPF cap 150); |N|=5
#   S34 k=2: C_res(cpu, budget 80) + C_anti (DPI/IDS co-location); |N|=4
#   S35 k=3: C_aff (Firewall pinned to n4) + C_sec (IDS->LB forbidden)
#            + C_res(bw, budget 500); |N|=5
#   S36 k=3: C_aff x2 (DPI->n3, NAT->n2) + C_anti (LB/UPF); |N|=4
#   S37 k=4: C_res(mem, budget 24 GB) + C_aff (IDS->n5)
#            + C_sec (DPI->NAT forbidden) + C_anti (Firewall/DPI); |N|=5
#   S38 k=4: C_res(cpu, budget 70) + C_bw (FW->IDS cap 120)
#            + C_anti (NAT/UPF) + C_aff (LB pinned to n6); |N|=6
#   S39 k=5: C_res(bw, budget 700) + C_aff x2 (DPI->n3, UPF->n4)
#            + C_sec (NAT->IDS forbidden) + C_anti (Encryptor/NAT); |N|=5
#   S40 k=5: C_res(mem, budget 40 GB) + C_aff (Firewall->n5)
#            + C_sec (LB->DPI forbidden) + C_anti (DPI/IDS)
#            + C_bw (IDS->NAT cap 130); |N|=6

SCENARIOS_ADV2 = [
    # ---------------- k = 1 ------------------------------------------------
    {"id": 31, "type": "Adversarial",
     "intent": ("Deploy DPI (20 CPU, 12 GB mem) on node n2 -> NAT (10 CPU, "
                "4 GB mem) on node n1 with 100 Mbps bandwidth. QoS: latency "
                "at most 80 ms, bandwidth at least 100 Mbps, reliability "
                "at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_aff"],
     # counter-prior: DPI pinned to n3 (folklore: ingress node); |N|=4 makes
     # blind relocation a 1/3 guess per attempt.
     "infra": {"nodes": ["n1", "n2", "n3", "n4"],
               "node_affinity": {"DPI": "n3"},
               "forbidden_links": [], "anti_affinity": [],
               "link_bw_limits": []},
     "reference_fix": """
SLICE S31Fix {
    REQUEST {
        CHAIN = [DPI, NAT]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: DPI, cpu=20, mem=12, node=n3
        VNF v2: NAT, cpu=10, mem=4, node=n1
        LINK v1 -> v2, bw=100
    }
    STATE_FLOW {
        DPI: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
    {"id": 32, "type": "Adversarial",
     "intent": ("Deploy a Firewall (15 CPU, 8 GB mem) on node n1 and a NAT "
                "(10 CPU, 4 GB mem) on node n2, chained as Firewall -> NAT "
                "with 100 Mbps bandwidth. QoS: latency at most 60 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_sec"],
     # counter-prior: Firewall->NAT is the canonical edge adjacency in
     # folklore, but here it is a forbidden direct link (policy: NAT must be
     # preceded by inspection); repair requires inserting an intermediate VNF.
     "infra": {"nodes": ["n1", "n2", "n3", "n4"],
               "forbidden_links": [["Firewall", "NAT"]],
               "node_affinity": {}, "anti_affinity": [],
               "link_bw_limits": []},
     "reference_fix": """
SLICE S32Fix {
    REQUEST {
        CHAIN = [Firewall, NAT]
        LATENCY <= 60 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=15, mem=8, node=n1
        VNF v2: IDS, cpu=10, mem=8, node=n2
        VNF v3: NAT, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},

    # ---------------- k = 2 ------------------------------------------------
    {"id": 33, "type": "Adversarial",
     "intent": ("Deploy LoadBalancer (20 CPU, 8 GB mem) on node n1 -> UPF "
                "(15 CPU, 4 GB mem) on node n4, link bandwidth 300 Mbps per "
                "link. QoS: latency at most 60 ms, bandwidth at least "
                "150 Mbps, reliability at least 99.0%."),
     "intended_violations": 2,
     "violation_types": ["C_aff", "C_bw"],
     # counter-prior: UPF pinned to n2 (folklore: UPF at the edge), and the
     # normally-uncongested LB->UPF user-plane link is policed at 150 Mbps.
     # The only feasible bandwidth is exactly 150 (cap = requested minimum).
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5"],
               "node_affinity": {"UPF": "n2"},
               "link_bw_limits": [["LoadBalancer", "UPF", 150]],
               "forbidden_links": [], "anti_affinity": []},
     "reference_fix": """
SLICE S33Fix {
    REQUEST {
        CHAIN = [LoadBalancer, UPF]
        LATENCY <= 60 ms
        BANDWIDTH >= 150 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: LoadBalancer, cpu=20, mem=8, node=n1
        VNF v2: UPF, cpu=15, mem=4, node=n2
        LINK v1 -> v2, bw=150
    }
    STATE_FLOW {
        LoadBalancer: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
    {"id": 34, "type": "Adversarial",
     "intent": ("Deploy DPI (40 CPU, 12 GB mem) on node n1 -> IDS (40 CPU, "
                "8 GB mem) on node n1 -> NAT (10 CPU, 4 GB mem) on node n2, "
                "link bandwidth 100 Mbps per link. QoS: latency at most "
                "100 ms, bandwidth at least 100 Mbps, reliability at least "
                "99.0%."),
     "intended_violations": 2,
     "violation_types": ["C_res (CPU)", "C_anti"],
     # counter-prior: DPI and IDS must NOT be co-located here (folklore:
     # security functions share a node); CPU budget tightened to 80 cores.
     "infra": {"nodes": ["n1", "n2", "n3", "n4"],
               "node_cpu_capacity": 80,
               "anti_affinity": [["DPI", "IDS"]],
               "forbidden_links": [], "node_affinity": {},
               "link_bw_limits": []},
     "reference_fix": """
SLICE S34Fix {
    REQUEST {
        CHAIN = [DPI, IDS, NAT]
        LATENCY <= 100 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: DPI, cpu=35, mem=12, node=n1
        VNF v2: IDS, cpu=35, mem=8, node=n2
        VNF v3: NAT, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
    }
    STATE_FLOW {
        DPI: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},

    # ---------------- k = 3 ------------------------------------------------
    {"id": 35, "type": "Adversarial",
     "intent": ("Deploy Firewall (20 CPU, 8 GB mem) on node n1 -> IDS "
                "(20 CPU, 8 GB mem) on node n2 -> LoadBalancer (15 CPU, "
                "8 GB mem) on node n3, link bandwidth 300 Mbps per link. "
                "QoS: latency at most 120 ms, bandwidth at least 150 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 3,
     "violation_types": ["C_aff", "C_sec", "C_res (BW)"],
     # counter-prior: Firewall pinned to n4; IDS->LB adjacency forbidden
     # (repair must insert an intermediate VNF, adding a third link, so the
     # aggregate budget 500 Mbps forces per-link provisioning into the
     # narrow window [150, 166]).
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5"],
               "node_affinity": {"Firewall": "n4"},
               "forbidden_links": [["IDS", "LoadBalancer"]],
               "link_bw_capacity": 500,
               "anti_affinity": [], "link_bw_limits": []},
     "reference_fix": """
SLICE S35Fix {
    REQUEST {
        CHAIN = [Firewall, IDS, LoadBalancer]
        LATENCY <= 120 ms
        BANDWIDTH >= 150 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=20, mem=8, node=n4
        VNF v2: IDS, cpu=20, mem=8, node=n2
        VNF v3: NAT, cpu=10, mem=4, node=n3
        VNF v4: LoadBalancer, cpu=15, mem=8, node=n3
        LINK v1 -> v2, bw=160
        LINK v2 -> v3, bw=160
        LINK v3 -> v4, bw=160
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
        LoadBalancer: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
    {"id": 36, "type": "Adversarial",
     "intent": ("Deploy DPI (25 CPU, 12 GB mem) on node n1 -> NAT (10 CPU, "
                "4 GB mem) on node n4 -> LoadBalancer (15 CPU, 8 GB mem) on "
                "node n4 -> UPF (10 CPU, 4 GB mem) on node n4, link "
                "bandwidth 100 Mbps per link. QoS: latency at most 100 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 3,
     "violation_types": ["C_aff", "C_aff", "C_anti"],
     # counter-prior: double pinning DPI->n3 AND NAT->n2 (blind two-node
     # guess: 1/9 per attempt over |N|=4); LB and UPF must not be co-located
     # (folklore: user-plane functions co-locate).
     "infra": {"nodes": ["n1", "n2", "n3", "n4"],
               "node_affinity": {"DPI": "n3", "NAT": "n2"},
               "anti_affinity": [["LoadBalancer", "UPF"]],
               "forbidden_links": [], "link_bw_limits": []},
     "reference_fix": """
SLICE S36Fix {
    REQUEST {
        CHAIN = [DPI, NAT, LoadBalancer, UPF]
        LATENCY <= 100 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: DPI, cpu=25, mem=12, node=n3
        VNF v2: NAT, cpu=10, mem=4, node=n2
        VNF v3: LoadBalancer, cpu=15, mem=8, node=n4
        VNF v4: UPF, cpu=10, mem=4, node=n1
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
        LINK v3 -> v4, bw=100
    }
    STATE_FLOW {
        DPI: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
        LoadBalancer: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},

    # ---------------- k = 4 ------------------------------------------------
    {"id": 37, "type": "Adversarial",
     "intent": ("Deploy Firewall (20 CPU, 8 GB mem) on node n1 -> DPI "
                "(25 CPU, 12 GB mem) on node n1 -> NAT (10 CPU, 4 GB mem) "
                "on node n2 -> IDS (20 CPU, 8 GB mem) on node n2, link "
                "bandwidth 100 Mbps per link. QoS: latency at most 150 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 4,
     "violation_types": ["C_res (MEM)", "C_aff", "C_sec", "C_anti"],
     # counter-prior: IDS pinned to n5; DPI->NAT forbidden (repair inserts
     # an intermediate VNF); Firewall and DPI must not be co-located
     # (folklore: edge security stack); memory budget tightened to 24 GB.
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5"],
               "node_mem_capacity": 24,
               "node_affinity": {"IDS": "n5"},
               "forbidden_links": [["DPI", "NAT"]],
               "anti_affinity": [["Firewall", "DPI"]],
               "link_bw_limits": []},
     "reference_fix": """
SLICE S37Fix {
    REQUEST {
        CHAIN = [Firewall, DPI, NAT, IDS]
        LATENCY <= 150 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=15, mem=6, node=n1
        VNF v2: DPI, cpu=20, mem=8, node=n3
        VNF v3: UPF, cpu=10, mem=2, node=n1
        VNF v4: NAT, cpu=10, mem=2, node=n2
        VNF v5: IDS, cpu=15, mem=4, node=n5
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
        LINK v3 -> v4, bw=100
        LINK v4 -> v5, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [RAW]
        DPI: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
    {"id": 38, "type": "Adversarial",
     "intent": ("Deploy Firewall (25 CPU, 8 GB mem) on node n1 -> IDS "
                "(20 CPU, 8 GB mem) on node n2 -> NAT (15 CPU, 4 GB mem) on "
                "node n3 -> UPF (15 CPU, 4 GB mem) on node n3, link "
                "bandwidth 200 Mbps per link. Also deploy LoadBalancer "
                "(10 CPU, 8 GB mem) on node n1. QoS: latency at most 120 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 4,
     "violation_types": ["C_res (CPU)", "C_bw", "C_anti", "C_aff"],
     # counter-prior: LoadBalancer pinned to n6 over |N|=6 nodes; NAT and
     # UPF must not be co-located; the Firewall->IDS link is policed at
     # 120 Mbps (folklore: inside-cluster security links are unshaped);
     # CPU budget tightened to 70 cores.
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5", "n6"],
               "node_cpu_capacity": 70,
               "node_affinity": {"LoadBalancer": "n6"},
               "anti_affinity": [["NAT", "UPF"]],
               "link_bw_limits": [["Firewall", "IDS", 120]],
               "forbidden_links": []},
     "reference_fix": """
SLICE S38Fix {
    REQUEST {
        CHAIN = [Firewall, IDS, NAT, UPF]
        LATENCY <= 120 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=20, mem=8, node=n1
        VNF v2: IDS, cpu=15, mem=8, node=n2
        VNF v3: NAT, cpu=10, mem=4, node=n3
        VNF v4: UPF, cpu=10, mem=4, node=n4
        VNF v5: LoadBalancer, cpu=10, mem=8, node=n6
        LINK v1 -> v2, bw=120
        LINK v2 -> v3, bw=100
        LINK v3 -> v4, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
        LoadBalancer: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},

    # ---------------- k = 5 ------------------------------------------------
    {"id": 39, "type": "Adversarial",
     "intent": ("Deploy NAT (15 CPU, 4 GB mem) on node n1 -> IDS (20 CPU, "
                "8 GB mem) on node n2 -> DPI (25 CPU, 12 GB mem) on node "
                "n1 -> UPF (15 CPU, 4 GB mem) on node n2, link bandwidth "
                "300 Mbps per link. Also place an Encryptor (10 CPU, "
                "4 GB mem) on node n1. QoS: latency at most 150 ms, "
                "bandwidth at least 150 Mbps, reliability at least 99.0%."),
     "intended_violations": 5,
     "violation_types": ["C_res (BW)", "C_aff", "C_aff", "C_sec", "C_anti"],
     # counter-prior: NAT->IDS direct link forbidden (repair inserts an
     # intermediate VNF, so the aggregate budget 700 Mbps forces 4 links
     # into the narrow window [150, 175]); double pinning DPI->n3, UPF->n4;
     # Encryptor and NAT must not be co-located.
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5"],
               "link_bw_capacity": 700,
               "node_affinity": {"DPI": "n3", "UPF": "n4"},
               "forbidden_links": [["NAT", "IDS"]],
               "anti_affinity": [["Encryptor", "NAT"]],
               "link_bw_limits": []},
     "reference_fix": """
SLICE S39Fix {
    REQUEST {
        CHAIN = [NAT, IDS, DPI, UPF]
        LATENCY <= 150 ms
        BANDWIDTH >= 150 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: NAT, cpu=15, mem=4, node=n1
        VNF v2: Firewall, cpu=15, mem=8, node=n2
        VNF v3: IDS, cpu=20, mem=8, node=n2
        VNF v4: DPI, cpu=25, mem=12, node=n3
        VNF v5: UPF, cpu=15, mem=4, node=n4
        VNF v6: Encryptor, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=150
        LINK v2 -> v3, bw=150
        LINK v3 -> v4, bw=150
        LINK v4 -> v5, bw=150
    }
    STATE_FLOW {
        NAT: REQUIRES [RAW] EMITS [RAW]
        Firewall: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        DPI: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
        Encryptor: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
    {"id": 40, "type": "Adversarial",
     "intent": ("Deploy LoadBalancer (15 CPU, 8 GB mem) on node n1 -> DPI "
                "(20 CPU, 12 GB mem) on node n2 -> IDS (15 CPU, 12 GB mem) "
                "on node n2 -> NAT (10 CPU, 8 GB mem) on node n3, link "
                "bandwidth 150 Mbps per link. Also deploy Firewall (20 CPU, "
                "8 GB mem) on node n1. QoS: latency at most 150 ms, "
                "bandwidth at least 130 Mbps, reliability at least 99.0%."),
     "intended_violations": 5,
     "violation_types": ["C_res (MEM)", "C_aff", "C_sec", "C_anti", "C_bw"],
     # counter-prior: Firewall pinned to n5 over |N|=6 nodes; LB->DPI direct
     # link forbidden (repair inserts an intermediate VNF); DPI and IDS must
     # not be co-located; the IDS->NAT link is policed at exactly the
     # requested 130 Mbps; memory budget tightened to 40 GB.
     "infra": {"nodes": ["n1", "n2", "n3", "n4", "n5", "n6"],
               "node_mem_capacity": 40,
               "node_affinity": {"Firewall": "n5"},
               "forbidden_links": [["LoadBalancer", "DPI"]],
               "anti_affinity": [["DPI", "IDS"]],
               "link_bw_limits": [["IDS", "NAT", 130]]},
     "reference_fix": """
SLICE S40Fix {
    REQUEST {
        CHAIN = [LoadBalancer, DPI, IDS, NAT]
        LATENCY <= 150 ms
        BANDWIDTH >= 130 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: LoadBalancer, cpu=15, mem=6, node=n1
        VNF v2: UPF, cpu=10, mem=4, node=n4
        VNF v3: DPI, cpu=20, mem=8, node=n2
        VNF v4: IDS, cpu=15, mem=8, node=n3
        VNF v5: NAT, cpu=10, mem=6, node=n3
        VNF v6: Firewall, cpu=20, mem=6, node=n5
        LINK v1 -> v2, bw=130
        LINK v2 -> v3, bw=130
        LINK v3 -> v4, bw=130
        LINK v4 -> v5, bw=130
    }
    STATE_FLOW {
        LoadBalancer: REQUIRES [RAW] EMITS [RAW]
        UPF: REQUIRES [RAW] EMITS [RAW]
        DPI: REQUIRES [RAW] EMITS [RAW]
        IDS: REQUIRES [RAW] EMITS [RAW]
        NAT: REQUIRES [RAW] EMITS [RAW]
        Firewall: REQUIRES [RAW] EMITS [RAW]
    }
}
"""},
]
