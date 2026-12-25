"""Domain models, deterministic 3-way match rules, and audited actions for Invoice Approval Auditor."""

from agent.domain.actions import PolicyViolationError, execute_operator_action
from agent.domain.models import LineComparison, RuleFinding
from agent.domain.rules import (
    build_overview_snapshot,
    compute_kpis,
    evaluate_invoice,
    evaluate_record,
    evaluate_records,
)

__all__ = [
    "LineComparison",
    "PolicyViolationError",
    "RuleFinding",
    "build_overview_snapshot",
    "compute_kpis",
    "evaluate_invoice",
    "evaluate_record",
    "evaluate_records",
    "execute_operator_action",
]
