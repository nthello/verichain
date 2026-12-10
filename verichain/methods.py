# methods.py — the compared methods. All LLM-based methods share the same
# LLM client and the same maximum repair budget M; they differ ONLY in the
# verification gate and in the feedback channel of the repair loop:
#
#   LLM-Raw        : generate -> deploy (no check at all)
#   LLM-Schema     : generate -> grammar check -> deploy (syntax only)
#   LLM-Reflect    : on rejection, repair with the 1-bit VAGUE signal
#                    "Deployment failed ..."
#   LLM-Reflect-Log: on rejection, repair with realistic SYMPTOM-LEVEL
#                    deployment logs (strengthened reflection)
#   LLM-Rule       : on rejection by the RULE-BASED checker, repair with
#                    PRECISE diagnostics (ablation isolating the SMT
#                    encoding from the precise-feedback loop)
#   Template       : deterministic rule-based translator (no LLM)
#   VeriChain      : on UNSAT from the SMT verifier, repair with PRECISE
#                    diagnostics; only verified configurations are deployed
#
# Per-round detail (violation counts, families, tracked-set size K) is
# recorded for the calibration analysis, and every gate-passing
# configuration is confirmed against the independent deployment emulator.

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from dsl_model import parse_dsl
from infra import NetworkEnv, Infrastructure, DEFAULT_INFRA
from smt_verifier import SMTVerifier
from rule_verifier import RuleVerifier
from verifier_base import format_diagnostics
from llm_client import LLMClient, extract_dsl, dsl_spec_for
from template import template_translate

MAX_REPAIRS = 3          # M: repair budget shared by all iterative methods

# Feedback channels, ordered by information content (the paper's RQ2 axis):
#   none < vague (1 bit) < logs (symptom-level) < precise (constraint-level)
METHOD_SPECS: Dict[str, dict] = {
    "LLM-Raw":        {"needs_llm": True,  "gate": "none",     "feedback": "none"},
    "LLM-Schema":     {"needs_llm": True,  "gate": "syntax",   "feedback": "none"},
    "LLM-Reflect":    {"needs_llm": True,  "gate": "deploy",   "feedback": "vague"},
    "LLM-Reflect-Log": {"needs_llm": True, "gate": "deploy",   "feedback": "logs"},
    "LLM-Rule":       {"needs_llm": True,  "gate": "rule",     "feedback": "precise"},
    "Template":       {"needs_llm": False, "gate": "none",     "feedback": "none"},
    "VeriChain":      {"needs_llm": True,  "gate": "smt",      "feedback": "precise"},
}
METHODS = list(METHOD_SPECS.keys())


@dataclass
class RunResult:
    method: str
    success: bool = False
    first_pass: bool = False          # initial configuration was valid
    intercepted: bool = False         # an invalid configuration was caught
    repaired: bool = False            # ... and subsequently fixed
    repairs_used: int = 0
    llm_calls: int = 0
    latency: float = 0.0
    syntax_errors: int = 0
    n_violations_first: int = 0       # violations in the first configuration
    violation_families: List[str] = field(default_factory=list)
    gate_pass: bool = False           # passed the method's own gate
    deploy_ok: bool = False           # accepted by the independent emulator
    # per-round detail for the calibration analysis:
    #   {"attempt": int, "stage": "parse"|"verify"|"deploy", "ok": bool,
    #    "n_violations": int|None, "families": [...], "n_tracked": int|None}
    rounds: List[dict] = field(default_factory=list)


class MethodRunner:
    def __init__(self, name: str, llm: Optional[LLMClient] = None,
                 max_repairs: int = MAX_REPAIRS,
                 infra: Infrastructure = DEFAULT_INFRA,
                 log_mode: str = "all"):
        assert name in METHOD_SPECS, f"unknown method {name}"
        self.name = name
        self.spec = METHOD_SPECS[name]
        if llm is None and self.spec["needs_llm"]:
            llm = LLMClient()
        self.llm = llm
        self.infra = infra
        self.env = NetworkEnv(infra)
        self.max_repairs = max_repairs
        self.log_mode = log_mode          # "all" | "first" (fail-fast logs)
        self.smt = SMTVerifier(infra) if self.spec["gate"] == "smt" else None
        self.rule = RuleVerifier(infra) if self.spec["gate"] == "rule" else None
        if self.llm is not None:
            # The runner is the single source of truth for the
            # infrastructure: the LLM's system prompt discloses exactly the
            # budgets and node vocabulary of self.infra (default infra ->
            # DSL_SPEC verbatim), so the prompt can never silently diverge
            # from the verifier's constraint model.
            self.llm.system_prompt = dsl_spec_for(self.infra)

    def run(self, intent: str) -> RunResult:
        t0 = time.time()
        calls0 = self.llm.call_count if self.llm is not None else 0
        r = RunResult(method=self.name)
        try:
            if self.name == "Template":
                self._run_template(intent, r)
            elif self.spec["gate"] in ("none", "syntax"):
                self._run_one_shot(intent, r)
            else:
                self._run_repair_loop(intent, r)
        except Exception as exc:  # API failures etc. count as failure
            try:
                print(f"    [{self.name}] exception: {exc}", flush=True)
            except OSError:
                pass  # broken console handle (e.g. after Windows standby)
            r.success = False
        r.latency = time.time() - t0
        r.llm_calls = (self.llm.call_count - calls0) if self.llm is not None else 0
        return r

    # -- Template ------------------------------------------------------
    def _run_template(self, intent: str, r: RunResult):
        dsl = template_translate(intent)
        config, err = parse_dsl(dsl) if dsl else (None, "no pattern matched")
        if config is None:
            r.rounds.append({"attempt": 0, "stage": "parse", "ok": False,
                             "n_violations": None, "families": [],
                             "n_tracked": None})
            r.success = False
            return
        r.deploy_ok = self.env.deploy(config)
        r.rounds.append({"attempt": 0, "stage": "deploy", "ok": r.deploy_ok,
                         "n_violations": None, "families": [],
                         "n_tracked": None})
        r.success = r.deploy_ok
        r.first_pass = r.success

    # -- LLM-Raw / LLM-Schema (single shot, no repair) ------------------
    def _run_one_shot(self, intent: str, r: RunResult):
        dsl_text = extract_dsl(self.llm.generate_config(intent))
        config, parse_err = parse_dsl(dsl_text)
        if config is None:
            r.syntax_errors += 1
            r.rounds.append({"attempt": 0, "stage": "parse", "ok": False,
                             "n_violations": None, "families": [],
                             "n_tracked": None})
            r.success = False
            return
        r.deploy_ok = self.env.deploy(config)
        r.gate_pass = True      # passed the (absent or syntax-only) gate
        r.rounds.append({"attempt": 0, "stage": "deploy", "ok": r.deploy_ok,
                         "n_violations": None, "families": [],
                         "n_tracked": None})
        r.success = r.deploy_ok
        r.first_pass = r.success

    # -- iterative repair loops (Reflect / Reflect-Log / Rule / VeriChain)
    def _run_repair_loop(self, intent: str, r: RunResult):
        gate = self.spec["gate"]
        dsl_text = extract_dsl(self.llm.generate_config(intent))

        for attempt in range(self.max_repairs + 1):
            config, parse_err = parse_dsl(dsl_text)

            # ---- stage 1: parse gate -----------------------------------
            if parse_err is not None:
                r.syntax_errors += 1
                r.rounds.append({"attempt": attempt, "stage": "parse",
                                 "ok": False, "n_violations": None,
                                 "families": [], "n_tracked": None})
                rejected, feedback = True, parse_err
            # ---- stage 2: semantic gate --------------------------------
            elif gate == "deploy":
                # deployment-outcome gate (Reflect / Reflect-Log)
                ok, logs = self.env.deploy_with_log(config, mode=self.log_mode)
                rejected = not ok
                r.rounds.append({"attempt": attempt, "stage": "deploy",
                                 "ok": ok, "n_violations": None,
                                 "families": [], "n_tracked": None})
                feedback = logs
            else:
                # verification gate (smt or rule backend)
                verifier = self.smt if gate == "smt" else self.rule
                sat, violations = verifier.verify(config)
                rejected = not sat
                r.rounds.append({"attempt": attempt, "stage": "verify",
                                 "ok": sat, "n_violations": len(violations),
                                 "families": sorted({v.family for v in violations}),
                                 "n_tracked": verifier.count_tracked(config)})
                feedback = format_diagnostics(violations)
                if attempt == 0:
                    r.n_violations_first = len(violations)
                    r.violation_families = sorted({v.family for v in violations})

            # ---- accepted? ----------------------------------------------
            if not rejected:
                r.gate_pass = True
                # v2 rigor: confirm gate-passing configurations against the
                # independent deployment emulator (verifier != env code).
                if gate in ("smt", "rule") and config is not None:
                    r.deploy_ok = self.env.deploy(config)
                else:
                    r.deploy_ok = True
                r.success = r.deploy_ok
                r.first_pass = (attempt == 0) and r.success
                if attempt > 0 and r.success:
                    r.repaired = True
                    r.repairs_used = attempt
                return

            # ---- rejected: repair or exhaust the budget ------------------
            r.intercepted = True
            if attempt == self.max_repairs:
                r.success = False
                return
            dsl_text = extract_dsl(self._repair(dsl_text, feedback, parse_err))

    def _repair(self, dsl_text: str, feedback: str,
                parse_err: Optional[str]) -> str:
        channel = self.spec["feedback"]
        if channel == "vague":
            # v1 semantics: the vague baseline receives NO diagnostics at
            # all, not even parser errors — its feedback is a single bit.
            return self.llm.repair_vague(dsl_text)
        if channel == "logs":
            # parser errors are part of the realistic controller log stream
            return self.llm.repair_with_logs(dsl_text, feedback)
        if channel == "precise":
            return self.llm.repair_precise(dsl_text, feedback)
        raise ValueError(f"method {self.name} has no repair channel")
