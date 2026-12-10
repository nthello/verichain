# verifier.py — backward-compatibility shim.
# Older scripts import from `verifier`; keep those imports working.
# New code should import from smt_verifier / rule_verifier / verifier_base
# directly.

from verifier_base import Violation, VerifierBase, format_diagnostics  # noqa: F401
from smt_verifier import SMTVerifier, VNF_TYPES, TYPE_ID  # noqa: F401
from rule_verifier import RuleVerifier  # noqa: F401
