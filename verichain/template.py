# template.py — rule-based template translator (no LLM): deterministic
# keyword/regex extraction. Shared by the Template baseline and the benchmark
# validation harness (check_scenarios.py).
#
# Handles the phrasings used in the benchmark intents:
#   instances : 'Type (X CPU, Y GB mem, nK)'            (node inside parens)
#               'Type (X CPU, Y GB mem) on node nK'     (node outside parens)
#               'N instances of Type (X CPU, Y GB mem each) on node nK'
#               'a Type (X CPU, Y GB mem) and a Type2 (...) on node nK'
#               'Type with [exactly] X CPU core[s] and Y GB mem on node nK'
#   chain     : the '->'-separated type sequence if present, else the
#               instance types in order of appearance
#   links     : greedy subsequence wiring of instances realizing the chain,
#               at the stated per-link bandwidth (default 100 Mbps)
#   state-flow: every type REQUIRES [RAW] EMITS [RAW] (tag continuity holds
#               along any path, since every node re-emits what it requires)

import re

_VNF_TYPES = ["Firewall", "DPI", "NAT", "LoadBalancer", "IDS", "Encryptor",
              "UPF", "VIDEO_OPT"]


def template_translate(intent: str) -> str:
    types_alt = "|".join(_VNF_TYPES)
    canon = {t.lower(): t for t in _VNF_TYPES}

    # ---- instance extraction (position-ordered, all phrasings) ------------
    found = []          # (pos, type, cpu, mem, node, count)
    paired_spans = []

    paired = re.compile(
        r"(" + types_alt + r")\s*\((\d+)\s*CPU,\s*(\d+)\s*GB\s*mem\)\s*and\s+a\s+"
        r"(" + types_alt + r")\s*\((\d+)\s*CPU,\s*(\d+)\s*GB\s*mem\)\s*on\s+node\s+(n\d+)",
        re.IGNORECASE)
    for m in paired.finditer(intent):
        found.append((m.start(), m.group(1), m.group(2), m.group(3), m.group(7), 1))
        found.append((m.start(4), m.group(4), m.group(5), m.group(6), m.group(7), 1))
        paired_spans.append((m.start(), m.end()))

    pats = [
        # "3 instances of Firewall (20 CPU, 8 GB mem each) on node n1"
        (re.compile(r"(\d+)\s+instances\s+of\s+(" + types_alt +
                    r")\s*\((\d+)\s*CPU,\s*(\d+)\s*GB\s*mem\s*each\)\s*on\s+node\s+(n\d+)",
                    re.IGNORECASE),
         lambda m: (m.group(2), m.group(3), m.group(4), m.group(5), int(m.group(1)))),
        # "Firewall (30 CPU, 8 GB mem, n1)"
        (re.compile(r"(" + types_alt + r")\s*\((\d+)\s*CPU,\s*(\d+)\s*GB\s*mem\s*,\s*(n\d+)\s*\)",
                    re.IGNORECASE),
         lambda m: (m.group(1), m.group(2), m.group(3), m.group(4), 1)),
        # "DPI (20 CPU, 12 GB mem) [is placed] on node n2"
        (re.compile(r"(" + types_alt + r")(?:\s+\w+){0,2}?\s*\((\d+)\s*CPU,\s*(\d+)\s*GB\s*mem\)"
                    r"\s*(?:is\s+placed\s+)?on\s+node\s+(n\d+)", re.IGNORECASE),
         lambda m: (m.group(1), m.group(2), m.group(3), m.group(4), 1)),
        # "Firewall with [exactly] 100 CPU core[s] and 32 GB mem on node n1"
        (re.compile(r"(" + types_alt + r")(?:\s+VNF)?\s+with\s+(?:exactly\s+)?(\d+)\s*CPU\s*cores?"
                    r"\s+and\s+(\d+)\s*GB\s*mem\s+on\s+node\s+(n\d+)", re.IGNORECASE),
         lambda m: (m.group(1), m.group(2), m.group(3), m.group(4), 1)),
    ]
    for pat, conv in pats:
        for m in pat.finditer(intent):
            if any(s <= m.start() < e for s, e in paired_spans):
                continue
            t, cpu, mem, node, cnt = conv(m)
            found.append((m.start(), t, cpu, mem, node, cnt))

    found.sort(key=lambda x: x[0])
    instances = []
    for _, t, cpu, mem, node, cnt in found:
        for _ in range(cnt):
            instances.append((canon[t.lower()], int(cpu), int(mem), node))
    if not instances:
        return ""

    # ---- requested chain ---------------------------------------------------
    if "->" in intent:
        chain = []
        for seg in intent.split("->"):
            m = re.search(types_alt, seg, re.IGNORECASE)
            if m:
                chain.append(canon[m.group(0).lower()])
    else:
        chain = [t for t, _, _, _ in instances]

    # ---- QoS requirements --------------------------------------------------
    def qos(metric_regex, default):
        m = re.search(metric_regex, intent, re.IGNORECASE)
        return m.group(1) if m else default

    lat = qos(r"latency at most\s*(\d+(?:\.\d+)?)\s*ms", "100")
    bwq = qos(r"bandwidth at least\s*(\d+(?:\.\d+)?)\s*Mbps", "100")
    rel = qos(r"reliability at least\s*(\d+(?:\.\d+)?)\s*%", "99.0")

    # ---- per-link bandwidth -------------------------------------------------
    n_links = max(len(chain) - 1, 1)
    mbw = (re.search(r"[Ll]ink bandwidth\s*(\d+)\s*Mbps", intent)
           or re.search(r"[Ee]ach link needs\s*(\d+)\s*Mbps", intent)
           or re.search(r"bandwidth budget of exactly\s*(\d+)\s*Mbps", intent)
           or re.search(r"with\s+(\d+)\s*Mbps\s+bandwidth", intent))
    if mbw and "split evenly" in intent:
        link_bw = max(int(mbw.group(1)) // n_links, 1)
    elif mbw:
        link_bw = int(mbw.group(1))
    else:
        link_bw = 100

    # ---- greedy subsequence wiring: link the instances that realize the chain
    links = []
    prev, ci = None, 0
    for idx, (t, _, _, _) in enumerate(instances, 1):
        if ci < len(chain) and t == chain[ci]:
            if prev is not None:
                links.append((prev, idx))
            prev, ci = idx, ci + 1

    # ---- emit DSL ------------------------------------------------------------
    lines = ["SLICE TemplateSlice {", "    REQUEST {"]
    lines.append("        CHAIN = [" + ", ".join(chain) + "]")
    lines.append(f"        LATENCY <= {lat} ms")
    lines.append(f"        BANDWIDTH >= {bwq} Mbps")
    lines.append(f"        RELIABILITY >= {rel} %")
    lines.append("    }")
    lines.append("    TOPOLOGY {")
    for i, (t, cpu, mem, node) in enumerate(instances, 1):
        lines.append(f"        VNF v{i}: {t}, cpu={cpu}, mem={mem}, node={node}")
    for a, b in links:
        lines.append(f"        LINK v{a} -> v{b}, bw={link_bw}")
    lines.append("    }")
    lines.append("    STATE_FLOW {")
    for t in dict.fromkeys(t for t, _, _, _ in instances):
        lines.append(f"        {t}: REQUIRES [RAW] EMITS [RAW]")
    lines.append("    }")
    lines.append("}")
    return "\n".join(lines)
