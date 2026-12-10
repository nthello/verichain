# test_verifier.py — unit tests for the SFC-DSL parser and the SMT verifier
# (no LLM / no API key needed)
# Run:  python3 test_verifier.py

from dsl_model import parse_dsl
from verifier import SMTVerifier, format_diagnostics
from infra import NetworkEnv, DEFAULT_INFRA

PASS, FAIL = 0, 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}")


VALID = """
SLICE GoodSlice {
    REQUEST {
        CHAIN = [Firewall, DPI, NAT]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=30, mem=8, node=n1
        VNF v2: DPI, cpu=30, mem=12, node=n1
        VNF v3: NAT, cpu=20, mem=4, node=n2
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
        DPI: REQUIRES [CLEANSED] EMITS [INSPECTED]
        NAT: REQUIRES [INSPECTED] EMITS [QOS_TAGGED]
    }
}
"""

# mirrors adversarial scenario S15: 5 simultaneous violations
S15_LIKE = """
SLICE S15 {
    REQUEST {
        CHAIN = [DPI, LoadBalancer]
        LATENCY <= 100 ms
        BANDWIDTH >= 400 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: DPI, cpu=50, mem=12, node=n2
        VNF v2: LoadBalancer, cpu=60, mem=12, node=n1
        VNF v3: NAT, cpu=10, mem=4, node=n2
        VNF v4: Firewall, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=800
    }
    STATE_FLOW {
        DPI: REQUIRES [RAW] EMITS [INSPECTED]
        LoadBalancer: REQUIRES [INSPECTED] EMITS [QOS_TAGGED]
        NAT: REQUIRES [RAW] EMITS [QOS_TAGGED]
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
    }
}
"""

# mirrors S14: 3 violations (CPU + affinity + anti-affinity)
S14_LIKE = """
SLICE S14 {
    REQUEST {
        CHAIN = [Firewall, NAT, DPI]
        LATENCY <= 120 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=20, mem=8, node=n1
        VNF v2: Firewall, cpu=20, mem=8, node=n1
        VNF v3: Firewall, cpu=20, mem=8, node=n1
        VNF v4: NAT, cpu=30, mem=8, node=n1
        VNF v5: NAT, cpu=30, mem=8, node=n1
        VNF v6: DPI, cpu=10, mem=12, node=n2
        LINK v1 -> v4, bw=100
        LINK v4 -> v6, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
        NAT: REQUIRES [CLEANSED] EMITS [QOS_TAGGED]
        DPI: REQUIRES [QOS_TAGGED] EMITS [INSPECTED]
    }
}
"""

# mirrors S12 (redesigned): 1 violation (aggregate bandwidth 3 x 400 = 1200 > 1000)
S12_LIKE = """
SLICE S12 {
    REQUEST {
        CHAIN = [Encryptor, Firewall, NAT, UPF]
        LATENCY <= 80 ms
        BANDWIDTH >= 300 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Encryptor, cpu=10, mem=4, node=n1
        VNF v2: Firewall, cpu=10, mem=4, node=n1
        VNF v3: NAT, cpu=10, mem=4, node=n2
        VNF v4: UPF, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=400
        LINK v2 -> v3, bw=400
        LINK v3 -> v4, bw=400
    }
    STATE_FLOW {
        Encryptor: REQUIRES [RAW] EMITS [ENCRYPTED]
        Firewall: REQUIRES [ENCRYPTED] EMITS [CLEANSED]
        NAT: REQUIRES [CLEANSED] EMITS [QOS_TAGGED]
        UPF: REQUIRES [QOS_TAGGED] EMITS [QOS_TAGGED]
    }
}
"""

# state-flow break: DPI requires CLEANSED but upstream Encryptor emits ENCRYPTED
FLOW_BROKEN = """
SLICE Broken {
    REQUEST {
        CHAIN = [Encryptor, DPI]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Encryptor, cpu=10, mem=4, node=n1
        VNF v2: DPI, cpu=10, mem=12, node=n1
        LINK v1 -> v2, bw=100
    }
    STATE_FLOW {
        Encryptor: REQUIRES [RAW] EMITS [ENCRYPTED]
        DPI: REQUIRES [CLEANSED] EMITS [INSPECTED]
    }
}
"""

SYNTAX_BROKEN = """
SLICE Bad {
    REQUEST {
        CHAIN = [Firewall]
        LATENCY <= 50 ms
    }
    TOPOLOGY {
        VNF v1: Firewall cpu=10, mem=8, node=n1
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
    }
}
"""


def mutated(doc, *repls):
    for a, b in repls:
        assert a in doc, f"mutation source not found: {a}"
        doc = doc.replace(a, b)
    return doc


def main():
    verifier = SMTVerifier()
    env = NetworkEnv(DEFAULT_INFRA)

    print("== parser tests ==")
    cfg, err = parse_dsl(VALID)
    check("valid config parses", cfg is not None and err is None)
    check("extracts chain + 3 QoS + 3 VNFs / 2 links / 3 rules",
          cfg and cfg.request.chain == ["Firewall", "DPI", "NAT"]
          and len(cfg.request.qos) == 3
          and len(cfg.vnfs) == 3 and len(cfg.links) == 2 and len(cfg.state_rules) == 3)
    check("QoS values extracted with units",
          cfg and cfg.request.qos["LATENCY"].value == 80.0
          and cfg.request.qos["RELIABILITY"].unit == "%")
    cfg_bad, err_bad = parse_dsl(SYNTAX_BROKEN)
    check("syntax error detected (missing comma)", cfg_bad is None and err_bad is not None)
    check("syntax error embeds ANTLR report", err_bad is not None and "line" in err_bad)

    print("== verifier: valid configuration ==")
    sat, viol = verifier.verify(cfg)
    check("valid config is SAT with zero violations", sat and len(viol) == 0)
    check("valid config deploys", env.deploy(cfg))

    print("== verifier: S15-like (5 violations) ==")
    cfg15, _ = parse_dsl(S15_LIKE)
    sat15, v15 = verifier.verify(cfg15)
    fams = sorted(x.label for x in v15)
    check("UNSAT", not sat15)
    check("exactly 5 violations", len(v15) == 5)
    check("families = CPU, 2x affinity, security, anti-affinity",
          sum("C_res" in f for f in fams) == 1 and
          sum("C_aff" in f for f in fams) == 2 and
          sum("C_sec" in f for f in fams) == 1 and
          sum("C_anti" in f for f in fams) == 1)
    check("diagnostics contain magnitudes", "130" in format_diagnostics(v15))
    check("deployment would reject it", not env.deploy(cfg15))

    print("== verifier: S14-like (3 violations) ==")
    cfg14, _ = parse_dsl(S14_LIKE)
    sat14, v14 = verifier.verify(cfg14)
    check("UNSAT with exactly 3 violations", (not sat14) and len(v14) == 3)

    print("== verifier: S12-like (1 violation) ==")
    cfg12, _ = parse_dsl(S12_LIKE)
    sat12, v12 = verifier.verify(cfg12)
    check("UNSAT with exactly 1 violation (aggregate BW)", (not sat12) and len(v12) == 1
          and v12[0].label == "C_res::bw")
    check("diagnostic states 1200 > 1000", "1200" in v12[0].message)

    print("== verifier: state-flow break ==")
    cfgf, _ = parse_dsl(FLOW_BROKEN)
    satf, vf = verifier.verify(cfgf)
    check("state-flow break detected", (not satf) and any(x.family == "C_flow" for x in vf))
    check("diagnostic names the missing tag", any("CLEANSED" in x.message for x in vf))

    print("== verifier: request-side families ==")
    # C_faith: requested type missing from deployment
    cfg_faith, _ = parse_dsl(mutated(VALID, ("VNF v3: NAT", "VNF v3: UPF"),
                                            ("LINK v2 -> v3", "LINK v2 -> v3"),
                                            ("NAT: REQUIRES", "UPF: REQUIRES")))
    sat_f, v_f = verifier.verify(cfg_faith)
    check("C_faith fires when a chain type is missing",
          (not sat_f) and any(x.family == "C_faith" for x in v_f))
    check("C_faith diagnostic names the missing type",
          any("NAT" in x.message for x in v_f if x.family == "C_faith"))

    # C_faith passes with an intermediate VNF inserted (subsequence semantics)
    cfg_sub, _ = parse_dsl(mutated(VALID,
        ("VNF v3: NAT, cpu=20, mem=4, node=n2",
         "VNF v3: NAT, cpu=20, mem=4, node=n2\n        VNF v9: Encryptor, cpu=5, mem=2, node=n2"),
        ("LINK v2 -> v3, bw=100", "LINK v2 -> v9, bw=100\n        LINK v9 -> v3, bw=100"),
        ("NAT: REQUIRES [INSPECTED] EMITS [QOS_TAGGED]",
         "NAT: REQUIRES [INSPECTED] EMITS [QOS_TAGGED]\n        Encryptor: REQUIRES [INSPECTED] EMITS [ENCRYPTED]")))
    sat_sub, v_sub = verifier.verify(cfg_sub)
    check("C_faith does NOT fire with an intermediate VNF (subsequence)",
          not any(x.family == "C_faith" for x in v_sub))

    # C_lat: latency budget exceeded (chain sums to 15+25+5=45 > 40)
    cfg_lat, _ = parse_dsl(mutated(VALID, ("LATENCY <= 80 ms", "LATENCY <= 40 ms")))
    sat_l, v_l = verifier.verify(cfg_lat)
    check("C_lat fires when catalog latency exceeds the request",
          (not sat_l) and any(x.family == "C_lat" for x in v_l))
    check("C_lat diagnostic states magnitudes",
          any("45" in x.message and "40" in x.message for x in v_l if x.family == "C_lat"))

    # C_bwmin: link provisioned below the requested service bandwidth
    cfg_bwm, _ = parse_dsl(mutated(VALID, ("BANDWIDTH >= 100 Mbps", "BANDWIDTH >= 500 Mbps")))
    sat_b, v_b = verifier.verify(cfg_bwm)
    check("C_bwmin fires per under-provisioned link",
          (not sat_b) and sum(x.family == "C_bwmin" for x in v_b) == 2)

    # C_rel: reliability budget exceeded
    cfg_rel, _ = parse_dsl(mutated(VALID, ("RELIABILITY >= 99.0 %", "RELIABILITY >= 99.9999 %")))
    sat_r, v_r = verifier.verify(cfg_rel)
    check("C_rel fires when chain reliability is insufficient",
          (not sat_r) and any(x.family == "C_rel" for x in v_r))

    # C_wf::qos: wrong operator direction
    cfg_qos, _ = parse_dsl(mutated(VALID, ("LATENCY <= 80 ms", "LATENCY >= 80 ms")))
    sat_q, v_q = verifier.verify(cfg_qos)
    check("C_wf::qos fires on wrong QoS operator",
          (not sat_q) and any("qos" in x.label for x in v_q))

    # C_res::mem: memory budget exceeded (40+30+4 = 74 > 64)
    cfg_mem, _ = parse_dsl(mutated(VALID, ("VNF v1: Firewall, cpu=30, mem=8",
                                           "VNF v1: Firewall, cpu=30, mem=40"),
                                   ("VNF v2: DPI, cpu=30, mem=12", "VNF v2: DPI, cpu=30, mem=30")))
    sat_m, v_m = verifier.verify(cfg_mem)
    check("C_res::mem fires when memory budget exceeded",
          (not sat_m) and any(x.label == "C_res::mem" for x in v_m))

    print("== template translator ==")
    from methods import template_translate
    from scenarios import SCENARIOS
    dsl_t = template_translate(SCENARIOS[0]["intent"])
    cfg_t, err_t = parse_dsl(dsl_t)
    check("template output parses for S1", cfg_t is not None)
    check("template output deploys for S1", cfg_t is not None and env.deploy(cfg_t))

    print("== closed-loop smoke test with a mock LLM ==")
    from methods import MethodRunner

    class MockLLM:
        """Returns the broken S15 config, then the valid one after precise feedback."""
        def __init__(self):
            self.call_count = 0
            self.calls = []
        def generate_config(self, intent):
            self.call_count += 1
            return S15_LIKE
        def repair_precise(self, config_text, diagnostics):
            self.call_count += 1
            self.calls.append(diagnostics)
            return VALID
        def repair_vague(self, config_text):
            self.call_count += 1
            return S15_LIKE  # vague feedback never helps here

    mock = MockLLM()
    r = MethodRunner("VeriChain", llm=mock).run("intent")
    check("VeriChain intercepts then repairs (success)", r.success and r.intercepted and r.repaired)
    check("VeriChain used exactly 2 LLM calls", mock.call_count == 2)
    check("precise feedback listed 5 violations", mock.calls and mock.calls[0].count("\n") + 1 == 5)

    mock2 = MockLLM()
    r2 = MethodRunner("LLM-Reflect", llm=mock2).run("intent")
    check("LLM-Reflect fails with vague feedback", (not r2.success) and r2.intercepted)
    check("LLM-Reflect exhausted M+1 calls", mock2.call_count == 4)

    print(f"\n{PASS} passed, {FAIL} failed")
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
