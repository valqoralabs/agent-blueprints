"""Typed domain models for Customer Support Triage."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class RuleFinding:
    rule_id: str
    record_id: str
    severity: str
    title: str
    detail: str
    metric_value: float
    threshold: float
    recommended_action: str
    policy_ref: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    provenance: str = "Domain Data"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ActionAuditEntry:
    action_id: str
    record_id: str
    action: str
    actor: str
    mode: str
    status: str
    note: str
    created_at: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
