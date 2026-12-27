"""Deterministic 0-LLM rules engine and KPI computation."""

from __future__ import annotations

from typing import Any, Dict, List

from agent.domain.models import RuleFinding


def evaluate_record(record: Dict[str, Any]) -> RuleFinding:
    """Evaluate a single operational record deterministically without any LLM call."""
    record_id = str(record.get("id") or "")
    title = str(record.get("title") or record_id)
    metric_label = str(record.get("metric_label") or "Value")
    metric_value = float(record.get("metric_value") or 0.0)
    threshold = float(record.get("threshold") or 0.0)
    status = str(record.get("status") or "open").lower()

    if threshold > 0 and metric_value >= threshold * 1.5 and status not in ("approved", "resolved"):
        return RuleFinding(
            rule_id="RULE-CRITICAL-THRESHOLD",
            record_id=record_id,
            severity="critical",
            title=f"{title} exceeded 1.5x threshold",
            detail=f"{metric_label} is {metric_value:.2f} vs threshold {threshold:.2f}.",
            metric_value=metric_value,
            threshold=threshold,
            recommended_action="escalate_or_review",
        )
    if threshold > 0 and metric_value > threshold and status not in ("approved", "resolved"):
        return RuleFinding(
            rule_id="RULE-THRESHOLD-BREACH",
            record_id=record_id,
            severity="warning",
            title=f"{title} above threshold",
            detail=f"{metric_label} is {metric_value:.2f} vs threshold {threshold:.2f}.",
            metric_value=metric_value,
            threshold=threshold,
            recommended_action="review",
        )
    return RuleFinding(
        rule_id="RULE-WITHIN-TOLERANCE",
        record_id=record_id,
        severity="ok",
        title=f"{title} within policy bounds",
        detail=f"{metric_label} is {metric_value:.2f} (threshold {threshold:.2f}).",
        metric_value=metric_value,
        threshold=threshold,
        recommended_action="none",
    )


def evaluate_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Run deterministic rules across all operational records."""
    return [evaluate_record(rec).to_dict() for rec in records]


def compute_kpis(records: List[Dict[str, Any]], findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute top-level KPI cards deterministically from records and rule findings."""
    total = len(records)
    flagged = sum(1 for r in records if str(r.get("status", "")).lower() == "flagged")
    critical = sum(1 for f in findings if f.get("severity") == "critical")
    healthy = sum(1 for f in findings if f.get("severity") == "ok")
    compliance_pct = round((healthy / total) * 100.0, 1) if total > 0 else 100.0

    return [
        {
            "id": "total_records",
            "label": "Monitored Records",
            "value": str(total),
            "delta": f"{healthy} within bounds",
            "tone": "neutral",
            "subtitle": "Active SQLite / DBConnector items",
        },
        {
            "id": "flagged_exceptions",
            "label": "Flagged Exceptions",
            "value": str(flagged),
            "delta": f"{critical} critical",
            "tone": "danger" if critical > 0 else ("warning" if flagged > 0 else "ok"),
            "subtitle": "Deterministic rule breaches",
        },
        {
            "id": "policy_compliance",
            "label": "Policy Compliance",
            "value": f"{compliance_pct:.1f}%",
            "delta": "0 LLM calls for scoring",
            "tone": "ok" if compliance_pct >= 80.0 else "warning",
            "subtitle": "Threshold & tolerance pass rate",
        },
    ]


def summarize_rule_breakdown(records: List[Dict[str, Any]], findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aggregate category / severity counts for the bottom breakdown card."""
    by_category: Dict[str, Dict[str, int]] = {}
    findings_by_id = {f["record_id"]: f for f in findings}
    for rec in records:
        cat = str(rec.get("category") or "General")
        bucket = by_category.setdefault(cat, {"total": 0, "flagged": 0})
        bucket["total"] += 1
        finding = findings_by_id.get(str(rec.get("id") or ""), {})
        if str(rec.get("status", "")).lower() == "flagged" or finding.get("severity") in ("critical", "warning"):
            bucket["flagged"] += 1

    out: List[Dict[str, Any]] = []
    for category, counts in sorted(by_category.items()):
        total = max(1, counts["total"])
        ok_pct = round(((total - counts["flagged"]) / total) * 100.0, 1)
        out.append(
            {
                "category": category,
                "total": counts["total"],
                "flagged": counts["flagged"],
                "healthy_pct": ok_pct,
            }
        )
    return out


def build_overview_snapshot(
    *,
    records: List[Dict[str, Any]],
    trend_series: List[Dict[str, Any]],
    audit_log: List[Dict[str, Any]],
    runtime_info: Dict[str, Any],
    agent_info: Dict[str, Any],
) -> Dict[str, Any]:
    """Assemble the complete `GET /api/state` payload deterministically."""
    findings = evaluate_records(records)
    finding_map = {f["record_id"]: f for f in findings}

    enriched_records: List[Dict[str, Any]] = []
    for rec in records:
        row = dict(rec)
        f = finding_map.get(str(rec.get("id") or ""))
        if f:
            row["rule_id"] = f["rule_id"]
            row["rule_detail"] = f["detail"]
            row["recommended_action"] = f["recommended_action"]
            row["provenance"] = f["provenance"]
        enriched_records.append(row)

    return {
        "status": "OK",
        "agent": agent_info,
        "kpis": compute_kpis(records, findings),
        "records": enriched_records,
        "findings": findings,
        "rule_breakdown": summarize_rule_breakdown(records, findings),
        "trend_series": trend_series,
        "audit_log": audit_log,
        "runtime": runtime_info,
    }
