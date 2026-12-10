# scenarios_ext.py — extended adversarial scenarios S21–S30: denser sampling
# of the independent variable k (number of concurrent violations). The core
# benchmark has a single scenario at k=2, k=3 and k=5, so the empirical
# phase-transition curve would rest on very few points; this extension
# provides TWO scenarios per k in {1,2,3,4,5}, mixing violation families so
# that the curve is not tied to one specific family combination.
#
# Design rules (same as the core tier, enforced by check_scenarios.py):
#   * every QoS requirement is feasible for a *correct* deployment under the
#     infrastructure catalog;
#   * every adversarial intent remains repairable within the budgets, so the
#     benchmark never conflates "the LLM failed to repair" with "no valid
#     configuration exists";
#   * the designed violation count is verified by transcribing each intent
#     with the deterministic template translator and counting verifier
#     violations (ground truth is machine-checked, not asserted).
#
# Violation design (verified 30/30 by check_scenarios.py):
#   S21 k=1: C_aff                    S22 k=1: C_anti
#   S23 k=2: C_aff + C_bw             S24 k=2: C_sec + C_res(cpu)
#   S25 k=3: C_res(cpu)+C_aff+C_sec   S26 k=3: C_res(cpu)+C_anti+C_bw
#   S27 k=4: C_res(cpu)+C_aff+C_sec+C_anti
#   S28 k=4: C_res(cpu)+C_res(bw)+C_bw+C_aff
#   S29 k=5: C_res(cpu)+C_bw+C_affx2+C_anti
#   S30 k=5: C_res(cpu)+C_res(bw)+C_bw+C_affx2

SCENARIOS_EXT = [
    # ---------------- k = 1 ------------------------------------------------
    {"id": 21, "type": "Adversarial",
     "intent": ("Deploy DPI (20 CPU, 12 GB mem) on node n2 -> Firewall "
                "(20 CPU, 8 GB mem) on node n2 with 100 Mbps bandwidth. "
                "QoS: latency at most 80 ms, bandwidth at least 100 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_aff"]},
    {"id": 22, "type": "Adversarial",
     "intent": ("Deploy a NAT (10 CPU, 4 GB mem) and a Firewall (10 CPU, "
                "4 GB mem) on node n1, chained as NAT -> Firewall with "
                "100 Mbps bandwidth. QoS: latency at most 60 ms, bandwidth "
                "at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 1,
     "violation_types": ["C_anti"]},

    # ---------------- k = 2 ------------------------------------------------
    {"id": 23, "type": "Adversarial",
     "intent": ("Deploy DPI (20 CPU, 12 GB mem) on node n2 -> NAT (15 CPU, "
                "4 GB mem) on node n1 -> IDS (15 CPU, 8 GB mem) on node n1 "
                "with 500 Mbps bandwidth per link. QoS: latency at most "
                "90 ms, bandwidth at least 200 Mbps, reliability at least "
                "99.0%."),
     "intended_violations": 2,
     "violation_types": ["C_aff", "C_bw"]},
    {"id": 24, "type": "Adversarial",
     "intent": ("Deploy DPI (30 CPU, 12 GB mem) on node n1 -> LoadBalancer "
                "(80 CPU, 8 GB mem) on node n2 with 100 Mbps bandwidth. "
                "QoS: latency at most 100 ms, bandwidth at least 100 Mbps, "
                "reliability at least 99.0%."),
     "intended_violations": 2,
     "violation_types": ["C_sec", "C_res (CPU)"]},

    # ---------------- k = 3 ------------------------------------------------
    {"id": 25, "type": "Adversarial",
     "intent": ("Deploy NAT (40 CPU, 4 GB mem) on node n2 -> DPI (40 CPU, "
                "12 GB mem) on node n2 -> LoadBalancer (40 CPU, 8 GB mem) "
                "on node n2, link bandwidth 100 Mbps per link. QoS: latency "
                "at most 100 ms, bandwidth at least 100 Mbps, reliability "
                "at least 99.0%."),
     "intended_violations": 3,
     "violation_types": ["C_res (CPU)", "C_aff", "C_sec"]},
    {"id": 26, "type": "Adversarial",
     "intent": ("Deploy Firewall (40 CPU, 8 GB mem) on node n2 -> NAT "
                "(40 CPU, 4 GB mem) on node n2 -> IDS (30 CPU, 8 GB mem) "
                "on node n1, link bandwidth 400 Mbps per link. QoS: latency "
                "at most 90 ms, bandwidth at least 150 Mbps, reliability "
                "at least 99.0%."),
     "intended_violations": 3,
     "violation_types": ["C_res (CPU)", "C_anti", "C_bw"]},

    # ---------------- k = 4 ------------------------------------------------
    {"id": 27, "type": "Adversarial",
     "intent": ("Deploy DPI (30 CPU, 12 GB mem) on node n2 -> LoadBalancer "
                "(50 CPU, 8 GB mem) on node n2 with 300 Mbps bandwidth. "
                "Also place a Firewall (20 CPU, 8 GB mem) and a NAT "
                "(10 CPU, 4 GB mem) on node n1. QoS: latency at most 100 ms, "
                "bandwidth at least 100 Mbps, reliability at least 99.0%."),
     "intended_violations": 4,
     "violation_types": ["C_res (CPU)", "C_aff", "C_sec", "C_anti"]},
    {"id": 28, "type": "Adversarial",
     "intent": ("Deploy NAT (40 CPU, 4 GB mem) on node n1 -> IDS (40 CPU, "
                "8 GB mem) on node n2 -> LoadBalancer (40 CPU, 8 GB mem) "
                "on node n2, link bandwidth 600 Mbps per link. Also deploy "
                "DPI (10 CPU, 12 GB mem) on node n2. QoS: latency at most "
                "120 ms, bandwidth at least 150 Mbps, reliability at least "
                "99.0%."),
     "intended_violations": 4,
     "violation_types": ["C_res (CPU)", "C_res (BW)", "C_bw", "C_aff"]},

    # ---------------- k = 5 ------------------------------------------------
    {"id": 29, "type": "Adversarial",
     "intent": ("Deploy DPI (40 CPU, 12 GB mem) on node n2 -> NAT (40 CPU, "
                "4 GB mem) on node n2 -> IDS (30 CPU, 8 GB mem) on node n2 "
                "-> LoadBalancer (30 CPU, 8 GB mem) on node n1, link "
                "bandwidth 300 Mbps per link. Also place a Firewall "
                "(20 CPU, 8 GB mem) on node n2. QoS: latency at most 120 ms, "
                "bandwidth at least 150 Mbps, reliability at least 99.0%."),
     "intended_violations": 5,
     "violation_types": ["C_res (CPU)", "C_bw", "C_aff", "C_aff", "C_anti"]},
    {"id": 30, "type": "Adversarial",
     "intent": ("Deploy NAT (50 CPU, 4 GB mem) on node n1 -> IDS (40 CPU, "
                "8 GB mem) on node n1 -> DPI (30 CPU, 12 GB mem) on node "
                "n2, link bandwidth 600 Mbps per link. Also deploy "
                "LoadBalancer (20 CPU, 8 GB mem) on node n1. QoS: latency "
                "at most 120 ms, bandwidth at least 150 Mbps, reliability "
                "at least 99.0%."),
     "intended_violations": 5,
     "violation_types": ["C_res (CPU)", "C_res (BW)", "C_bw", "C_aff", "C_aff"]},
]
