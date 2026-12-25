"""Typed domain models for Invoice Approval Auditor (3-Way PO Matching)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict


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
    evidence: Dict[str, Any] = field(default_factory=dict)
    provenance: str = "Domain Data"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LineComparison:
    sku: str
    description: str
    qty_invoiced: float
    unit_price_usd: float
    billed_usd: float
    po_unit_price_usd: float
    po_qty_ordered: float
    grn_qty_received: float
    expected_usd: float
    variance_usd: float
    status: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
