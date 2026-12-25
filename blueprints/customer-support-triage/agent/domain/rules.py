"""Deterministic 0-LLM support triage rules, urgency scoring, and KPI computation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.domain.models import RuleFinding

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"

TIER_WEIGHT = {
    "Enterprise": 20,
    "Growth": 10,
    "Starter": 4,
}

AUTO_CREDIT_CAP = {
    "Enterprise": 250.0,
    "Growth": 100.0,
    "Starter": 100.0,
}


def load_policies() -> Dict[str, Any]:
    path = DATA_DIR / "policies.json"
    if not path.exists():
        return {"policies": [], "approved_snippets": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def compute_urgency_score(record: Dict[str, Any]) -> int:
    """Compute a deterministic 0-100 urgency score with zero LLM calls."""
    status = str(record.get("status") or "open").lower()
    if status in ("approved", "resolved"):
        return 10

    elapsed = float(record.get("metric_value") or 0.0)
    sla = max(1.0, float(record.get("threshold") or 60.0))
    ratio = elapsed / sla
    tier = str(record.get("account_tier") or "Starter")
    category = str(record.get("category") or "")
    credit_usd = float(record.get("requested_credit_usd") or 0.0)
    prior_replies = int(record.get("prior_replies") or 0)
    cap = AUTO_CREDIT_CAP.get(tier, 100.0)

    score = min(40, int(round(ratio * 28)))
    score += TIER_WEIGHT.get(tier, 4)
    if category == "Security":
        score += 25
    if credit_usd > cap:
        score += 18
    score += min(20, prior_replies * 6)
    return max(0, min(100, score))


def evaluate_record_findings(record: Dict[str, Any]) -> List[RuleFinding]:
    """Return every deterministic policy finding applicable to a ticket."""
    record_id = str(record.get("id") or "")
    title = str(record.get("title") or record_id)
    elapsed = float(record.get("metric_value") or 0.0)
    sla = float(record.get("threshold") or 0.0)
    status = str(record.get("status") or "open").lower()
    category = str(record.get("category") or "")
    tier = str(record.get("account_tier") or "Starter")
    credit_usd = float(record.get("requested_credit_usd") or 0.0)
    prior_replies = int(record.get("prior_replies") or 0)
    cap = AUTO_CREDIT_CAP.get(tier, 100.0)

    if status in ("approved", "resolved"):
        return [
            RuleFinding(
                rule_id="RULE-WITHIN-SLA",
                record_id=record_id,
                severity="ok",
                title=f"{record_id} cleared and approved",
                detail=f"Reply approved with {elapsed:.0f} min elapsed vs {sla:.0f} min SLA target.",
                metric_value=elapsed,
                threshold=sla,
                recommended_action="none",
                policy_ref=str(record.get("policy_ref") or ""),
                evidence={"status": status, "elapsed_min": elapsed, "sla_min": sla},
            )
        ]

    findings: List[RuleFinding] = []

    if sla > 0 and elapsed >= sla * 1.5:
        findings.append(
            RuleFinding(
                rule_id="RULE-SLA-CRITICAL",
                record_id=record_id,
                severity="critical",
                title=f"Critical SLA breach ({elapsed / sla:.2f}x target)",
                detail=f"Elapsed wait is {elapsed:.0f} min against {sla:.0f} min SLA ({elapsed - sla:.0f} min overdue).",
                metric_value=elapsed,
                threshold=sla,
                recommended_action="escalate",
                policy_ref="POL-SLA-ENTERPRISE" if tier == "Enterprise" else "POL-SLA-SECURITY",
                evidence={"elapsed_min": elapsed, "sla_min": sla, "overdue_min": round(elapsed - sla, 1)},
            )
        )
    elif sla > 0 and elapsed > sla:
        findings.append(
            RuleFinding(
                rule_id="RULE-SLA-BREACH",
                record_id=record_id,
                severity="warning",
                title=f"SLA exceeded by {elapsed - sla:.0f} min",
                detail=f"Elapsed wait is {elapsed:.0f} min against {sla:.0f} min SLA.",
                metric_value=elapsed,
                threshold=sla,
                recommended_action="approve",
                policy_ref="POL-SLA-ACCESS" if category == "Access" else "POL-SLA-ENTERPRISE",
                evidence={"elapsed_min": elapsed, "sla_min": sla, "overdue_min": round(elapsed - sla, 1)},
            )
        )

    if category == "Security":
        findings.append(
            RuleFinding(
                rule_id="RULE-SECURITY-ESC",
                record_id=record_id,
                severity="critical",
                title="Security incident requires specialist sign-off",
                detail=f"{title} involves security exposure and requires Security Response review before sending.",
                metric_value=elapsed,
                threshold=sla,
                recommended_action="escalate",
                policy_ref="POL-SLA-SECURITY",
                evidence={"category": category, "tier": tier},
            )
        )

    if credit_usd > cap:
        findings.append(
            RuleFinding(
                rule_id="RULE-REFUND-CAP",
                record_id=record_id,
                severity="warning" if credit_usd < cap * 1.8 else "critical",
                title=f"Requested credit ${credit_usd:,.2f} exceeds ${cap:,.2f} cap",
                detail=f"{tier} auto-credit limit is ${cap:,.2f}; Finance/Lead sign-off required before promising refund.",
                metric_value=credit_usd,
                threshold=cap,
                recommended_action="escalate",
                policy_ref="POL-REFUND-CAP",
                evidence={"requested_credit_usd": credit_usd, "tier_cap_usd": cap, "excess_usd": round(credit_usd - cap, 2)},
            )
        )

    if prior_replies >= 3:
        findings.append(
            RuleFinding(
                rule_id="RULE-REPEAT-CONTACT",
                record_id=record_id,
                severity="warning",
                title=f"Repeat contact churn risk ({prior_replies} follow-ups)",
                detail=f"Customer sent {prior_replies} prior messages without resolution; supervisor check recommended.",
                metric_value=float(prior_replies),
                threshold=3.0,
                recommended_action="escalate",
                policy_ref="POL-REPEAT-CHURN",
                evidence={"prior_replies": prior_replies, "threshold_replies": 3},
            )
        )

    if not findings:
        findings.append(
            RuleFinding(
                rule_id="RULE-WITHIN-SLA",
                record_id=record_id,
                severity="ok",
                title="Within SLA and policy limits",
                detail=f"Elapsed {elapsed:.0f} min of {sla:.0f} min SLA; draft reply ready for sign-off.",
                metric_value=elapsed,
                threshold=sla,
                recommended_action="approve",
                policy_ref=str(record.get("policy_ref") or ""),
                evidence={"elapsed_min": elapsed, "sla_min": sla, "requested_credit_usd": credit_usd},
            )
        )

    return findings


def evaluate_record(record: Dict[str, Any]) -> RuleFinding:
    """Return the highest-severity deterministic rule finding for a ticket."""
    findings = evaluate_record_findings(record)
    rank = {"critical": 3, "warning": 2, "ok": 1}
    return sorted(findings, key=lambda f: rank.get(f.severity, 0), reverse=True)[0]


def evaluate_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [evaluate_record(rec).to_dict() for rec in records]


def compute_kpis(records: List[Dict[str, Any]], findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    total = len(records)
    open_queue = sum(1 for r in records if str(r.get("status", "")).lower() not in ("approved", "resolved", "rejected"))
    pending_approval = sum(1 for r in records if str(r.get("status", "")).lower() in ("flagged", "open", "revision_requested"))
    breaches = sum(1 for f in findings if f.get("severity") in ("critical", "warning"))
    critical = sum(1 for f in findings if f.get("severity") == "critical")
    healthy = sum(1 for f in findings if f.get("severity") == "ok")
    compliance_pct = round((healthy / total) * 100.0, 1) if total > 0 else 100.0

    return [
        {
            "id": "open_queue",
            "label": "Open Queue",
            "value": str(open_queue),
            "delta": f"{total} total tickets",
            "tone": "neutral",
            "subtitle": "Active inbound conversations",
        },
        {
            "id": "sla_breaches",
            "label": "SLA & Policy Flags",
            "value": str(breaches),
            "delta": f"{critical} critical",
            "tone": "danger" if critical > 0 else ("warning" if breaches > 0 else "ok"),
            "subtitle": "0-LLM breach & cap triggers",
        },
        {
            "id": "pending_approval",
            "label": "Pending Sign-Off",
            "value": str(pending_approval),
            "delta": "Approval gate active",
            "tone": "warning" if pending_approval > 0 else "ok",
            "subtitle": "Staged before external send",
        },
        {
            "id": "sla_compliance",
            "label": "SLA Compliance",
            "value": f"{compliance_pct:.1f}%",
            "delta": f"{healthy}/{total} compliant",
            "tone": "ok" if compliance_pct >= 75.0 else "warning",
            "subtitle": "Target: >= 85% within window",
        },
    ]


def summarize_rule_breakdown(records: List[Dict[str, Any]], findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_category: Dict[str, Dict[str, int]] = {}
    findings_by_id = {f["record_id"]: f for f in findings}
    for rec in records:
        cat = str(rec.get("category") or "General")
        bucket = by_category.setdefault(cat, {"total": 0, "flagged": 0})
        bucket["total"] += 1
        finding = findings_by_id.get(str(rec.get("id") or ""), {})
        if str(rec.get("status", "")).lower() in ("flagged", "escalated") or finding.get("severity") in ("critical", "warning"):
            bucket["flagged"] += 1

    return [
        {
            "category": category,
            "total": counts["total"],
            "flagged": counts["flagged"],
            "healthy_pct": round(((max(1, counts["total"]) - counts["flagged"]) / max(1, counts["total"])) * 100.0, 1),
        }
        for category, counts in sorted(by_category.items())
    ]


def build_overview_snapshot(
    *,
    records: List[Dict[str, Any]],
    trend_series: List[Dict[str, Any]],
    audit_log: List[Dict[str, Any]],
    runtime_info: Dict[str, Any],
    agent_info: Dict[str, Any],
    policies: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    primary_findings = evaluate_records(records)
    finding_map = {f["record_id"]: f for f in primary_findings}

    enriched_records: List[Dict[str, Any]] = []
    for rec in records:
        row = dict(rec)
        all_f = [f.to_dict() for f in evaluate_record_findings(rec)]
        primary = finding_map.get(str(rec.get("id") or ""))
        row["urgency_score"] = compute_urgency_score(rec)
        row["findings"] = all_f
        if primary:
            row["rule_id"] = primary["rule_id"]
            row["rule_detail"] = primary["detail"]
            row["severity"] = primary["severity"] if row.get("status") not in ("approved", "resolved") else "ok"
            row["recommended_action"] = primary["recommended_action"]
            row["provenance"] = primary["provenance"]
        enriched_records.append(row)

    enriched_records.sort(key=lambda r: (-int(r.get("urgency_score", 0)), str(r.get("id", ""))))

    return {
        "status": "OK",
        "agent": agent_info,
        "kpis": compute_kpis(records, primary_findings),
        "records": enriched_records,
        "findings": primary_findings,
        "policies": policies if policies is not None else load_policies().get("policies", []),
        "rule_breakdown": summarize_rule_breakdown(records, primary_findings),
        "trend_series": trend_series,
        "audit_log": audit_log,
        "runtime": runtime_info,
    }
