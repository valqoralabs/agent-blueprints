"""Typed domain dataclasses for Field Ticket Auditor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class AuditFinding:
    rule_id: str
    ticket_id: str
    line_no: Optional[int]
    severity: str  # "critical" | "warning" | "ok"
    title: str
    detail: str
    billed_usd: float
    contract_usd: float
    variance_usd: float
    clause_ref: str = ""
    evidence_ref: str = ""
    recommended_action: str = ""
    provenance: str = "MSA Rate Sheet & AFE Ledger"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuditedLineItem:
    line_no: int
    rate_code: str
    description: str
    category: str
    qty: float
    unit: str
    multiplier: float
    max_ot_multiplier: float
    ot_preapproved: bool
    billed_rate_usd: float
    contract_rate_usd: float
    flat_cap_usd: Optional[float]
    clause_ref: str
    billed_usd: float
    contract_usd: float
    variance_usd: float
    rule_id: str
    severity: str
    evidence_ref: str = ""
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AfeUtilization:
    afe_id: str
    po_number: str
    well_name: str
    district: str
    description: str
    budget_cap_usd: float
    prior_committed_usd: float
    active_tickets_usd: float
    disputed_tickets_usd: float
    projected_total_usd: float
    remaining_usd: float
    utilization_pct: float
    warning_threshold_pct: float
    approver_role: str
    status: str  # "ok" | "warning" | "breach"
    ticket_count: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuditedTicket:
    ticket_id: str
    vendor_id: str
    vendor_name: str
    msa_number: str
    afe_id: str
    po_number: str
    well_name: str
    service_date: str
    submitted_at: str
    field_signer: str
    work_summary: str
    workflow_status: str
    updated_at: str
    billed_usd: float
    contract_usd: float
    variance_usd: float
    line_variance_usd: float
    clean_pass: bool
    severity: str
    primary_rule_id: str
    anomaly_codes: List[str] = field(default_factory=list)
    evidence_badges: List[Dict[str, str]] = field(default_factory=list)
    recommended_action: str = ""
    line_items: List[Dict[str, Any]] = field(default_factory=list)
    findings: List[Dict[str, Any]] = field(default_factory=list)
    afe_utilization: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
