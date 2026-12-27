"""Typed domain models for the agent's operational workspace."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class DomainRecord:
    id: str
    title: str
    category: str
    owner: str
    metric_label: str
    metric_value: float
    threshold: float
    status: str
    severity: str
    summary: str
    period: str
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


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


@dataclass(frozen=True)
class OverviewSnapshot:
    status: str
    agent: Dict[str, Any]
    kpis: List[Dict[str, Any]]
    records: List[Dict[str, Any]]
    findings: List[Dict[str, Any]]
    rule_breakdown: List[Dict[str, Any]]
    trend_series: List[Dict[str, Any]]
    audit_log: List[Dict[str, Any]]
    runtime: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
