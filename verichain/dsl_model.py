# dsl_model.py — SFC-DSL (tri-view) semantic-model extraction
# Semantic-model extraction: walks the ANTLR parse tree of a DSL document
# and builds the Python semantic model used by the verifier.
#
# The semantic model of a slice configuration d is the triple
#     [[ d ]] = ( request, deployment, state_rules )
# where
#     request    = (chain, qos)                       — what the operator wants
#     deployment = (V, type, cpu, mem, node, E, bw)   — the candidate realization
#     state_rules: type -> (requires, emits)          — packet-processing behavior

from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Optional

from antlr4 import InputStream, CommonTokenStream
from antlr4.error.ErrorListener import ErrorListener
from slice_dslLexer import slice_dslLexer
from slice_dslParser import slice_dslParser
from slice_dslVisitor import slice_dslVisitor


class _CollectingErrorListener(ErrorListener):
    """Collects ANTLR syntax-error messages instead of printing them to
    stderr, so they can be fed back to the LLM as precise diagnostics."""

    def __init__(self):
        super().__init__()
        self.messages = []

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        self.messages.append(f"line {line}:{column} {msg}")


# ---------------------------------------------------------------------------
# REQUEST view
# ---------------------------------------------------------------------------
@dataclass
class QosRequirement:
    """One QoS requirement from the REQUEST view, e.g. LATENCY <= 80 ms."""
    metric: str       # 'LATENCY' | 'BANDWIDTH' | 'RELIABILITY'
    op: str           # '<=' | '>=' | '=='
    value: float
    unit: str = ""    # 'ms' | 'Mbps' | '%' | ''


@dataclass
class Request:
    """The operator's service request: an ordered VNF-type chain plus QoS."""
    chain: List[str] = field(default_factory=list)        # e.g. ['Firewall','DPI','IDS']
    qos: Dict[str, QosRequirement] = field(default_factory=dict)  # metric -> requirement


# ---------------------------------------------------------------------------
# TOPOLOGY (deployment) view
# ---------------------------------------------------------------------------
@dataclass
class VnfInstance:
    """One VNF instance declared in the TOPOLOGY section."""
    vid: str          # instance identifier, e.g. "v1"
    vtype: str        # VNF type, e.g. "Firewall"
    cpu: int          # CPU-core demand
    mem: int          # memory demand (GB)
    node: str         # placement node, e.g. "n1"


@dataclass
class Link:
    """One directed inter-VNF link with a bandwidth demand (Mbps)."""
    src: str          # source VNF instance id
    dst: str          # destination VNF instance id
    bw: int           # bandwidth demand in Mbps


# ---------------------------------------------------------------------------
# STATE_FLOW view
# ---------------------------------------------------------------------------
@dataclass
class StateRule:
    """Packet-processing state transition of one VNF type."""
    vtype: str
    requires: List[str]
    emits: List[str]


@dataclass
class SliceConfig:
    """Complete semantic model of one SLICE block (all three views)."""
    name: str = ""
    request: Request = field(default_factory=Request)
    vnfs: Dict[str, VnfInstance] = field(default_factory=dict)      # vid -> VnfInstance
    links: List[Link] = field(default_factory=list)
    state_rules: Dict[str, StateRule] = field(default_factory=dict)  # vtype -> StateRule

    def type_of(self, vid: str) -> str:
        return self.vnfs[vid].vtype if vid in self.vnfs else "Unknown"


class SliceExtractor(slice_dslVisitor):
    """ANTLR visitor that turns a parse tree into a list of SliceConfig."""

    def visitConfig(self, ctx):
        configs = []
        for child in ctx.getChildren():
            if hasattr(child, "accept"):
                result = child.accept(self)
                if isinstance(result, SliceConfig):
                    configs.append(result)
        return configs

    def visitSlice(self, ctx):
        cfg = SliceConfig(name=ctx.ID().getText())
        for child in ctx.getChildren():
            if not hasattr(child, "accept"):
                continue
            result = child.accept(self)
            if isinstance(result, Request):
                cfg.request = result
            elif isinstance(result, dict) and "vnfs" in result:      # topology section
                cfg.vnfs = result["vnfs"]
                cfg.links = result["links"]
            elif isinstance(result, dict) and "state_rules" in result:
                cfg.state_rules = result["state_rules"]
        return cfg

    # ---- REQUEST view ----
    def visitRequest(self, ctx):
        req = Request()
        for child in ctx.getChildren():
            if not hasattr(child, "accept"):
                continue
            result = child.accept(self)
            if isinstance(result, list):                 # vnf_type_list
                req.chain = result
            elif isinstance(result, QosRequirement):
                req.qos[result.metric] = result
        return req

    def visitVnf_type_list(self, ctx):
        return [t.getText() for t in ctx.VNF_TYPE()]

    def visitQos_decl(self, ctx):
        unit = ctx.unit().getText() if ctx.unit() is not None else ""
        return QosRequirement(
            metric=ctx.METRIC().getText(),
            op=ctx.OP().getText(),
            value=float(ctx.number().getText()),
            unit=unit,
        )

    # ---- TOPOLOGY view ----
    def visitTopology(self, ctx):
        vnfs, links = {}, []
        for child in ctx.getChildren():
            if not hasattr(child, "accept"):
                continue
            result = child.accept(self)
            if isinstance(result, VnfInstance):
                vnfs[result.vid] = result
            elif isinstance(result, Link):
                links.append(result)
        return {"vnfs": vnfs, "links": links}

    def visitVnf_decl(self, ctx):
        ints = ctx.INT()
        return VnfInstance(
            vid=ctx.ID().getText(),
            vtype=ctx.VNF_TYPE().getText(),
            cpu=int(ints[0].getText()),
            mem=int(ints[1].getText()),
            node=ctx.NODE_ID().getText(),
        )

    def visitLink_decl(self, ctx):
        ids = ctx.ID()
        return Link(src=ids[0].getText(), dst=ids[1].getText(),
                    bw=int(ctx.INT().getText()))

    # ---- STATE_FLOW view ----
    def visitState_flow(self, ctx):
        rules = {}
        for child in ctx.getChildren():
            if not hasattr(child, "accept"):
                continue
            result = child.accept(self)
            if isinstance(result, StateRule):
                rules[result.vtype] = result
        return {"state_rules": rules}

    def visitState_rule(self, ctx):
        tag_lists = []
        for child in ctx.getChildren():
            if hasattr(child, "accept"):
                result = child.accept(self)
                if isinstance(result, list):
                    tag_lists.append(result)
        return StateRule(
            vtype=ctx.VNF_TYPE().getText(),
            requires=tag_lists[0] if len(tag_lists) >= 1 else [],
            emits=tag_lists[1] if len(tag_lists) >= 2 else [],
        )

    def visitTag_list(self, ctx):
        return [t.getText() for t in ctx.TAG()]


def parse_dsl(text: str) -> Tuple[Optional[SliceConfig], Optional[str]]:
    """Parse one DSL document. Returns (config, None) or (None, error message).

    The error message embeds the ANTLR parser's own report (e.g.
    "line 3:16 mismatched input 'firewall' expecting VNF_TYPE") so that the
    repair loop receives actionable, precise syntax diagnostics.
    """
    try:
        listener = _CollectingErrorListener()
        input_stream = InputStream(text)
        lexer = slice_dslLexer(input_stream)
        lexer.removeErrorListeners()
        lexer.addErrorListener(listener)
        token_stream = CommonTokenStream(lexer)
        parser = slice_dslParser(token_stream)
        parser.removeErrorListeners()
        parser.addErrorListener(listener)
        tree = parser.config()
        if listener.messages:
            detail = "; ".join(listener.messages[:5])
            return None, ("Syntax error: the configuration violates the DSL "
                          f"grammar. Parser report: {detail}")
        configs = tree.accept(SliceExtractor())
        if not configs:
            return None, "Syntax error: no SLICE block could be extracted."
        return configs[0], None
    except Exception as exc:  # lexer-level failure etc.
        return None, f"Syntax error: {exc}"
