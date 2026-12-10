# llm_client.py — LLM access layer. Credentials are read from environment
# variables only (never hard-code API keys in source files):
#   export DASHSCOPE_API_KEY="sk-..."
#   export VERICHAIN_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"   (optional)
#   export VERICHAIN_MODEL="deepseek-v4.1-flash-1017"                               (optional)
#
# repair_with_logs() implements the symptom-level reflection baseline
# LLM-Reflect-Log: repair driven by realistic deployment logs instead of the
# 1-bit failure signal.

import os
import re
import time

from openai import (OpenAI, APIConnectionError, APITimeoutError,
                    InternalServerError, RateLimitError, BadRequestError)

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash-1017"  # DashScope alias used for the runs

# Transient-error resilience: a network blip must not be recorded as a
# *method* failure. We retry the HTTP request with exponential backoff; the
# paper's "LLM calls" metric counts logical calls, so call_count is
# incremented exactly once per _chat invocation regardless of how many HTTP
# attempts were needed.
MAX_HTTP_RETRIES = 4          # 4 retries => up to 5 HTTP attempts
RETRY_BASE_DELAY_S = 5.0      # 5s, 15s, 45s, 135s
PER_CALL_TIMEOUT_S = 120.0    # fail fast instead of hanging on a dead socket

# Reasoning-effort control: reasoning models served over the DashScope
# OpenAI-compatible endpoint can run a high thinking effort by default, which
# can make a single structured-translation call take minutes and blow past
# any client timeout. Our task is constrained DSL generation, so we default
# to "low". Override with the environment variable, e.g.:
#   set VERICHAIN_REASONING_EFFORT=medium   (Windows) / export ... (Unix)
# Behaviour (see _thinking_kwargs): the knob travels in extra_body together
# with enable_thinking; levels are low | medium | xhigh (minimal maps to low,
# high/max map to xhigh); "off" disables thinking; "default" sends nothing.
# If the endpoint rejects the knob with a 400, it is dropped for the rest of
# the process instead of failing runs.
REASONING_EFFORT = os.environ.get("VERICHAIN_REASONING_EFFORT", "low").strip().lower()

_EXTRA_KW_DISABLED = False

_THINKING_LEVELS = ("low", "medium", "xhigh")


def _thinking_kwargs() -> dict:
    if _EXTRA_KW_DISABLED:
        return {}
    level = REASONING_EFFORT
    if level in ("", "default", "none"):
        return {}
    if level == "off":
        return {"extra_body": {"enable_thinking": False}}
    if level == "minimal":      # documented alias -> low
        level = "low"
    elif level in ("high", "max"):  # documented aliases -> xhigh
        level = "xhigh"
    if level not in _THINKING_LEVELS:
        try:
            print(f"    [LLM] WARNING: unknown VERICHAIN_REASONING_EFFORT="
                  f"{REASONING_EFFORT!r}; falling back to 'low'", flush=True)
        except OSError:
            pass
        level = "low"
    return {"extra_body": {"enable_thinking": True, "reasoning_effort": level}}

# ---------------------------------------------------------------------------
# Shared HTTP client (process-wide singleton)
# ---------------------------------------------------------------------------
_SHARED_CLIENT = None


def _shared_openai_client() -> OpenAI:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None:
        api_key = os.environ.get("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError(
                "DASHSCOPE_API_KEY is not set. Export your key first, e.g.:\n"
                '  export DASHSCOPE_API_KEY="sk-..."')
        _SHARED_CLIENT = OpenAI(
            api_key=api_key,
            base_url=os.environ.get("VERICHAIN_BASE_URL", DEFAULT_BASE_URL),
            timeout=PER_CALL_TIMEOUT_S,
            max_retries=0)  # retries handled explicitly in _chat()
    return _SHARED_CLIENT

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

DSL_SPEC = """\
You are a network orchestration engineer. Translate the operator's intent into a
configuration written in the following domain-specific language (DSL).

The DSL has THREE views: REQUEST (what the operator wants), TOPOLOGY (the
candidate deployment), and STATE_FLOW (packet-processing behavior).

DSL grammar (EBNF):
  config    ::= 'SLICE' ID '{' request topology state_flow '}'
  request   ::= 'REQUEST' '{' 'CHAIN' '=' '[' vnf_type_list ']' qos_decl+ '}'
  vnf_type_list ::= VNF_TYPE (',' VNF_TYPE)*
  qos_decl  ::= METRIC OP number unit?
  METRIC    ::= LATENCY | BANDWIDTH | RELIABILITY
  OP        ::= '<=' | '>=' | '=='
  unit      ::= 'ms' | 'Mbps' | '%'
  topology  ::= 'TOPOLOGY' '{' vnf_decl+ link_decl* '}'
  vnf_decl  ::= 'VNF' ID ':' VNF_TYPE ',' 'cpu' '=' INT ',' 'mem' '=' INT ',' 'node' '=' NODE_ID
  link_decl ::= 'LINK' ID '->' ID ',' 'bw' '=' INT
  state_flow::= 'STATE_FLOW' '{' state_rule+ '}'
  state_rule::= VNF_TYPE ':' 'REQUIRES' '[' tag_list ']' 'EMITS' '[' tag_list ']'
  VNF_TYPE  ::= Firewall | DPI | NAT | LoadBalancer | IDS | Encryptor | UPF | VIDEO_OPT
  TAG       ::= RAW | ENCRYPTED | DECRYPTED | CLEANSED | INSPECTED | QOS_TAGGED
  NODE_ID   ::= n1 | n2

The grammar is CASE-SENSITIVE: VNF types and tags must be written exactly as
listed above (e.g. 'Firewall', not 'firewall' or 'FIREWALL').

Field units: cpu = CPU cores (integer), mem = GB (integer), bw = Mbps (integer),
LATENCY in ms, BANDWIDTH in Mbps, RELIABILITY in percent.
QoS operator directions: LATENCY must use '<=', BANDWIDTH and RELIABILITY must
use '>='.

Infrastructure budgets (visible): total cpu <= 100 cores, total mem <= 64 GB,
total link bandwidth <= 1000 Mbps.

VNF catalog (infrastructure-owned implementation properties, for reference —
transcribe the operator's QoS request exactly even if it looks infeasible;
the verifier checks feasibility):
  type         latency_ms  reliability
  Firewall     15          99.95%
  DPI          25          99.9%
  NAT          5           99.99%
  LoadBalancer 10          99.99%
  IDS          20          99.95%
  Encryptor    10          99.99%
  UPF          5           99.999%
  VIDEO_OPT    30          99.9%

State-flow ontology (typical usage):
  RAW        unprocessed traffic entering the chain
  Firewall   RAW -> CLEANSED
  DPI        CLEANSED -> INSPECTED
  IDS        CLEANSED or INSPECTED -> INSPECTED
  Encryptor  any -> ENCRYPTED
  NAT        passes received tags through and adds QOS_TAGGED
  LoadBalancer passes received tags through and adds QOS_TAGGED
  UPF        passes received tags through and adds QOS_TAGGED

Rules:
1. REQUEST.CHAIN lists the VNF types of the service chain in order, exactly as
   the operator requested. QoS requirements are transcribed exactly.
2. Every VNF type used in TOPOLOGY must have exactly one STATE_FLOW rule.
3. For every link a -> b, the tags that b requires must be provided by the
   upstream VNFs (state-flow continuity).
4. The TOPOLOGY must realize the requested chain as a directed path in the
   same type order (additional side-chain VNFs are allowed).
5. Output ONLY the DSL configuration. No markdown, no explanation.

Example:
SLICE ExampleSlice {
    REQUEST {
        CHAIN = [Firewall, DPI, UPF]
        LATENCY <= 80 ms
        BANDWIDTH >= 100 Mbps
        RELIABILITY >= 99.0 %
    }
    TOPOLOGY {
        VNF v1: Firewall, cpu=20, mem=8, node=n1
        VNF v2: DPI, cpu=30, mem=12, node=n1
        VNF v3: UPF, cpu=10, mem=4, node=n2
        LINK v1 -> v2, bw=100
        LINK v2 -> v3, bw=100
    }
    STATE_FLOW {
        Firewall: REQUIRES [RAW] EMITS [CLEANSED]
        DPI: REQUIRES [CLEANSED] EMITS [INSPECTED]
        UPF: REQUIRES [INSPECTED] EMITS [QOS_TAGGED]
    }
}"""

def dsl_spec_for(infra) -> str:
    """System prompt whose *visible* infrastructure fields (resource budgets,
    node-id vocabulary) match the given infrastructure.

    Built by targeted replacement on DSL_SPEC, so for the default
    infrastructure every replacement is a no-op and the returned string is
    byte-identical to DSL_SPEC — the S1–S30 prompts are preserved verbatim.
    The implicit policy families (security, affinity, anti-affinity,
    per-link caps) are NEVER disclosed here: they are the information
    asymmetry the benchmark measures. Used for the anti-prior tier S31–S40,
    where each scenario carries its own infrastructure (scenarios_adv2.py).
    """
    if infra is None:
        return DSL_SPEC
    spec = DSL_SPEC.replace(
        "NODE_ID   ::= n1 | n2",
        "NODE_ID   ::= " + " | ".join(infra.nodes))
    spec = spec.replace(
        "total cpu <= 100 cores, total mem <= 64 GB,\n"
        "total link bandwidth <= 1000 Mbps.",
        f"total cpu <= {infra.node_cpu_capacity} cores, "
        f"total mem <= {infra.node_mem_capacity} GB,\n"
        f"total link bandwidth <= {infra.link_bw_capacity} Mbps.")
    return spec


GENERATION_PROMPT = """\
Translate the following operator intent into a DSL configuration.
Follow the intent faithfully (VNF types, CPU values, placement nodes and
bandwidth values exactly as requested).

Intent: {intent}

Output ONLY the DSL configuration."""

# Vague feedback used by the LLM-Reflect baseline (deliberately uninformative,
# a 1-bit signal: the weakest feedback channel)
VAGUE_REPAIR_PROMPT = """\
The following network configuration was REJECTED at deployment time.

Faulty configuration:
{config}

Deployment feedback: "Deployment failed. The configuration violates one or
more resource or policy constraints."

Identify the problem yourself and provide a corrected DSL configuration.
Output ONLY the corrected DSL configuration."""

# Symptom-level feedback used by the LLM-Reflect-Log baseline: realistic
# orchestrator logs — admission-control errors, datapath probe failures, SLA
# monitor warnings. The logs localize *manifestations* but never name the
# constraint catalog or the violated policy families.
LOG_REPAIR_PROMPT = """\
The following network configuration was REJECTED at deployment time.

Faulty configuration:
{config}

The deployment controller returned the following logs:
{logs}

Analyze the logs, identify the underlying problem(s), and provide a corrected
DSL configuration. Output ONLY the corrected DSL configuration."""

# Precise feedback used by VeriChain and the LLM-Rule ablation (verifier
# diagnostics, constraint-level)
PRECISE_REPAIR_PROMPT = """\
The following network configuration was rejected by the formal verifier.

Faulty configuration:
{config}

The verifier reported exactly the following violation(s):
{diagnostics}

Repair the configuration so that ALL listed violations are resolved, while
staying as close as possible to the operator's original intent. Output ONLY
the corrected DSL configuration."""


class LLMClient:
    def __init__(self, model: str = None, temperature_generate: float = 0.3,
                 temperature_repair: float = 0.1, infra=None):
        if not os.environ.get("DASHSCOPE_API_KEY"):
            raise RuntimeError(
                "DASHSCOPE_API_KEY is not set. Export your key first, e.g.:\n"
                '  export DASHSCOPE_API_KEY="sk-..."')
        self.client = _shared_openai_client()
        self.model = model or os.environ.get("VERICHAIN_MODEL", DEFAULT_MODEL)
        self.t_gen = temperature_generate
        self.t_rep = temperature_repair
        self.call_count = 0
        # System prompt whose disclosed budgets/node vocabulary match the
        # infrastructure under test (default: DSL_SPEC verbatim). The
        # MethodRunner overwrites this from its own infra, so the prompt can
        # never silently diverge from the verifier's infrastructure.
        self.system_prompt = dsl_spec_for(infra)

    def _chat(self, system: str, user: str, temperature: float) -> str:
        global _EXTRA_KW_DISABLED
        self.call_count += 1  # logical call; HTTP retries below don't count
        extra = _thinking_kwargs()
        delay = RETRY_BASE_DELAY_S
        attempt = 0
        while True:
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    temperature=temperature,
                    max_tokens=2048,
                    **extra)
                return response.choices[0].message.content
            except BadRequestError as exc:
                if extra:
                    # The endpoint rejected the reasoning knob itself: drop it
                    # permanently and retry immediately -- never fail a run
                    # over a parameter-compatibility issue.
                    _EXTRA_KW_DISABLED = True
                    extra = {}
                    try:
                        print(f"    [LLM] endpoint rejected reasoning knob "
                              f"({str(exc)[:120]}); continuing without it",
                              flush=True)
                    except OSError:
                        pass
                    continue
                raise
            except (APIConnectionError, APITimeoutError,
                    InternalServerError, RateLimitError) as exc:
                if attempt >= MAX_HTTP_RETRIES:
                    raise
                attempt += 1
                try:
                    print(f"    [LLM] transient API error ({type(exc).__name__}); "
                          f"retrying in {delay:.0f}s "
                          f"(attempt {attempt}/{MAX_HTTP_RETRIES})", flush=True)
                except OSError:
                    pass  # broken console handle; retry anyway
                time.sleep(delay)
                delay *= 3

    def generate_config(self, intent: str) -> str:
        return self._chat(self.system_prompt,
                          GENERATION_PROMPT.format(intent=intent),
                          self.t_gen)

    def repair_vague(self, config_text: str) -> str:
        return self._chat(self.system_prompt,
                          VAGUE_REPAIR_PROMPT.format(config=config_text),
                          self.t_rep)

    def repair_with_logs(self, config_text: str, logs: str) -> str:
        return self._chat(self.system_prompt,
                          LOG_REPAIR_PROMPT.format(config=config_text,
                                                   logs=logs),
                          self.t_rep)

    def repair_precise(self, config_text: str, diagnostics: str) -> str:
        return self._chat(self.system_prompt,
                          PRECISE_REPAIR_PROMPT.format(config=config_text,
                                                       diagnostics=diagnostics),
                          self.t_rep)


def extract_dsl(text: str) -> str:
    """Strip possible markdown fences / chatter around the DSL document."""
    if text is None:
        return ""
    text = text.strip()
    m = re.search(r"```(?:\w*)\s*\n?(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("SLICE")
    if start != -1:
        end = text.rfind("}")
        if end != -1:
            return text[start:end + 1].strip()
    return text
