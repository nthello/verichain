# verifier_base.py — verifier abstraction shared by the SMT verifier and the
# rule-based checker.
#
# Both backends implement the SAME logical contract — the eleven constraint
# families of the paper — behind one interface:
#
#     verify(config) -> (sat: bool, violations: List[Violation])
#     count_tracked(config) -> int      # K, the number of tracked instances
#
# This makes the verification gate *pluggable*: swapping SMTVerifier for
# RuleVerifier changes the implementation of the gate while keeping the
# diagnostic contract and the repair loop identical, isolating the
# contribution of the SMT encoding from the contribution of precise
# feedback.

from dataclasses import dataclass
from typing import List, Tuple

from dsl_model import SliceConfig
from infra import Infrastructure, DEFAULT_INFRA


@dataclass
class Violation:
    """One precise, machine-located constraint violation."""
    family: str     # constraint family id, e.g. "C_res", "C_sec", "C_flow"
    label: str      # tracked-instance label (unique per instantiation)
    message: str    # human-readable diagnostic fed back to the LLM


class VerifierBase:
    """Interface of a verification gate backend."""

    name = "abstract"

    def __init__(self, infra: Infrastructure = DEFAULT_INFRA):
        self.infra = infra

    def verify(self, config: SliceConfig) -> Tuple[bool, List[Violation]]:
        raise NotImplementedError

    def count_tracked(self, config: SliceConfig) -> int:
        """K(config, infra): the number of tracked constraint instances
        (the denominator of the ambiguity-set analysis, Prop. 4/5)."""
        raise NotImplementedError


def format_diagnostics(violations: List[Violation]) -> str:
    """Render the violation set as the repair-prompt diagnostic block."""
    lines = []
    for i, v in enumerate(violations, 1):
        lines.append(f"{i}. [{v.family}] {v.message}")
    return "\n".join(lines)
