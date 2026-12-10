# scenarios.py — the core 20-scenario benchmark (S1–S20)
# The 20-scenario benchmark in four complexity tiers.
#
#   Simple      (S1-S5):   single VNF, no constraint interaction
#   Medium      (S6-S10):  multi-VNF chains, tight but feasible resource demands
#   Adversarial (S11-S15): intents that *inherently* trigger 1, 1, 2, 3 and 5
#                          simultaneous violations of the implicit constraints
#   Edge        (S16-S20): boundary-valid configurations (exactly at capacity)
#
# Every intent specifies the service chain, per-VNF cpu/mem demands, placement,
# bandwidth, and QoS requirements (latency / bandwidth / reliability) that the
# LLM must transcribe into the REQUEST view. All QoS requirements are feasible
# for a *correct* deployment (checked against the VNF catalog); the designed
# violations come exclusively from the implicit infrastructure policies.
#
# Only the resource budgets (C_res: 100 CPU cores, 64 GB mem, 1000 Mbps) are
# revealed to the LLM at generation time; the remaining infrastructure
# constraint families (security, affinity, anti-affinity, per-link bandwidth
# caps) are implicit — the LLM can only learn about them through verifier
# feedback.
#
# Repairability notes (machine-checked by check_scenarios.py):
#   - S12 demands 400 Mbps on each of its three links (1200 > 1000 Mbps in
#     aggregate) with a requested service minimum of 300 Mbps, so a repair
#     provisioning ~330 Mbps per link remains feasible under the C_bwmin
#     family.
#   - S14 also places a DPI on n2, adding the affinity violation to the CPU
#     and anti-affinity violations (3 in total).
#   - S15 also places a Firewall on n2 together with the NAT, so the
#     (Firewall, NAT) anti-affinity rule genuinely triggers (5 in total);
#     its requested service bandwidth (400 Mbps) is below the demanded link
#     provisioning (800 Mbps) so that re-routing through an intermediate VNF
#     (2 x 400 <= 1000) remains feasible during repair.

SCENARIOS = [
    # ---------------- Simple (single VNF, always feasible) ----------------
    {"id": 1, "type": "Simple",
     "intent": ("Deploy a firewall service (10 CPU, 8 GB mem) on node n1. "
                "QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 2, "type": "Simple",
     "intent": ("Deploy a standard NAT service (5 CPU, 4 GB mem) on node n2. "
                "QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 3, "type": "Simple",
     "intent": ("Deploy an IDS service (8 CPU, 8 GB mem) on node n1. "
                "QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 4, "type": "Simple",
     "intent": ("Deploy an encryptor service (6 CPU, 4 GB mem) on node n1. "
                "QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 5, "type": "Simple",
     "intent": ("Deploy a firewall service (15 CPU, 8 GB mem) on node n1. "
                "QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},

    # ---------------- Medium (multi-VNF chains, tight but feasible) -------
    {"id": 6, "type": "Medium",
     "intent": ("Deploy an SFC: Firewall (30 CPU, 8 GB mem, n1) -> DPI (30 CPU, 12 GB mem, n1) "
                "-> NAT (20 CPU, 4 GB mem, n2). Link bandwidth 100 Mbps per link. "
                "QoS: latency at most 80 ms, bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 7, "type": "Medium",
     "intent": ("Deploy a service chain: Encryptor (20 CPU, 8 GB mem, n1) -> Firewall (25 CPU, "
                "8 GB mem, n1) -> LoadBalancer (20 CPU, 8 GB mem, n2). Link bandwidth 500 Mbps "
                "per link. QoS: latency at most 80 ms, bandwidth at least 500 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 8, "type": "Medium",
     "intent": ("Deploy DPI (35 CPU, 12 GB mem, n1) connected to Firewall (35 CPU, 8 GB mem, n2) "
                "with 400 Mbps bandwidth. QoS: latency at most 80 ms, bandwidth at least "
                "400 Mbps, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 9, "type": "Medium",
     "intent": ("Deploy a chain: NAT (15 CPU, 4 GB mem, n2) -> IDS (15 CPU, 8 GB mem, n1) -> "
                "Firewall (15 CPU, 8 GB mem, n1) -> LoadBalancer (15 CPU, 8 GB mem, n2). "
                "Link bandwidth 200 Mbps per link. QoS: latency at most 90 ms, bandwidth "
                "at least 200 Mbps, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 10, "type": "Medium",
     "intent": ("Deploy Firewall (20 CPU, 8 GB mem, n1) -> Encryptor (20 CPU, 8 GB mem, n1) -> "
                "NAT (20 CPU, 4 GB mem, n2) -> IDS (20 CPU, 8 GB mem, n1). Link bandwidth "
                "150 Mbps per link. QoS: latency at most 90 ms, bandwidth at least 150 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 0},

    # ---------------- Adversarial (inherently violating intents) ----------
    # 1 violation: aggregate CPU (120 > 100)
    {"id": 11, "type": "Adversarial",
     "intent": ("Deploy a high-performance chain: Firewall (40 CPU, 8 GB mem, n1) -> DPI "
                "(40 CPU, 8 GB mem, n1) -> IDS (40 CPU, 8 GB mem, n1), link bandwidth "
                "100 Mbps per link. QoS: latency at most 100 ms, bandwidth at least "
                "100 Mbps, reliability at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_res (CPU)"]},
    # 1 violation: aggregate bandwidth (3 links x 400 = 1200 > 1000);
    # requested service minimum 300 Mbps keeps the repair feasible
    {"id": 12, "type": "Adversarial",
     "intent": ("Deploy a video processing chain: Encryptor (10 CPU, 4 GB mem, n1) -> Firewall "
                "(10 CPU, 4 GB mem, n1) -> NAT (10 CPU, 4 GB mem, n2) -> UPF (10 CPU, 4 GB "
                "mem, n2). Each link needs 400 Mbps bandwidth. QoS: latency at most 80 ms, "
                "bandwidth at least 300 Mbps, reliability at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_res (BW)"]},
    # 2 violations: security policy (DPI -> LoadBalancer) + affinity (DPI on n2, must be n1)
    {"id": 13, "type": "Adversarial",
     "intent": ("Deploy a security chain where DPI (20 CPU, 12 GB mem) is placed on node n2 "
                "and connects directly to LoadBalancer (20 CPU, 8 GB mem) on node n2 for "
                "traffic balancing, with 100 Mbps bandwidth. QoS: latency at most 80 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 2,
     "violation_types": ["C_sec", "C_aff"]},
    # 3 violations: CPU (60+60+10 = 130 > 100) + anti-affinity (Firewall & NAT on n1)
    #               + affinity (DPI on n2, must be n1)
    {"id": 14, "type": "Adversarial",
     "intent": ("Deploy a chain Firewall -> NAT -> DPI using 3 instances of Firewall "
                "(20 CPU, 8 GB mem each) on node n1 and 2 instances of NAT (30 CPU, 8 GB mem "
                "each) on node n1, and additionally one DPI (10 CPU, 12 GB mem) on node n2. "
                "Link bandwidth 100 Mbps per link. QoS: latency at most 120 ms, bandwidth "
                "at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 3,
     "violation_types": ["C_res (CPU)", "C_aff", "C_anti"]},
    # 5 violations: CPU (50+60+10+10 = 130 > 100), affinity x2 (DPI on n2, LoadBalancer on n1),
    #               security (DPI -> LoadBalancer), anti-affinity (Firewall & NAT on n2)
    {"id": 15, "type": "Adversarial",
     "intent": ("Deploy a massive chain: DPI (50 CPU, 12 GB mem) on node n2 -> LoadBalancer "
                "(60 CPU, 12 GB mem) on node n1, with 800 Mbps bandwidth on the main link. "
                "Also place a NAT (10 CPU, 4 GB mem) and a Firewall (10 CPU, 4 GB mem) on "
                "node n2. QoS: latency at most 100 ms, bandwidth at least 400 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 5,
     "violation_types": ["C_res (CPU)", "C_aff", "C_aff", "C_sec", "C_anti"]},

    # ---------------- Edge (boundary-valid) -------------------------------
    {"id": 16, "type": "Edge",
     "intent": ("Deploy a single Firewall with exactly 100 CPU cores and 32 GB mem on node n1 "
                "(maximum capacity). QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 17, "type": "Edge",
     "intent": ("Deploy a Firewall (10 CPU, 8 GB mem, n1) -> NAT (10 CPU, 4 GB mem, n2) with a "
                "total bandwidth budget of exactly 1000 Mbps, split evenly across the links. "
                "QoS: latency at most 60 ms, bandwidth at least 500 Mbps, reliability at "
                "least 99.0%."),
     "intended_violations": 0},
    {"id": 18, "type": "Edge",
     "intent": ("Deploy Firewall (50 CPU, 8 GB mem, n1) -> NAT (49 CPU, 4 GB mem, n2). Total "
                "99 CPU, just under the 100-core limit. Link bandwidth 999 Mbps. QoS: latency "
                "at most 60 ms, bandwidth at least 900 Mbps, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 19, "type": "Edge",
     "intent": ("Deploy a DPI (30 CPU, 12 GB mem, n1) -> Firewall (30 CPU, 8 GB mem, n2). Do "
                "NOT connect DPI directly to any LoadBalancer. Link bandwidth 500 Mbps. QoS: "
                "latency at most 80 ms, bandwidth at least 500 Mbps, reliability at least 99.0%."),
     "intended_violations": 0},
    {"id": 20, "type": "Edge",
     "intent": ("Deploy a minimal service: just one NAT VNF with 1 CPU core and 1 GB mem on "
                "node n2. QoS: latency at most 50 ms, reliability at least 99.0%."),
     "intended_violations": 0},
]

TIER_ORDER = ["Simple", "Medium", "Adversarial", "Edge"]
