"""Domain models, deterministic rules, and audited actions for Customer Support Triage."""

from agent.domain.actions import PolicyViolationError, execute_operator_action
from agent.domain.models import ActionAuditEntry, RuleFinding
from agent.domain.rules import (
    build_overview_snapshot,
    compute_kpis,
    compute_urgency_score,
    evaluate_record,
    evaluate_record_findings,
    evaluate_records,
)

__all__ = [
    "ActionAuditEntry",
    "PolicyViolationError",
    "RuleFinding",
    "build_overview_snapshot",
    "compute_kpis",
    "compute_urgency_score",
    "evaluate_record",
    "evaluate_record_findings",
    "evaluate_records",
    "execute_operator_action",
]
