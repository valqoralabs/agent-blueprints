"""Deterministic 0-LLM 3-way PO/GRN/Invoice audit engine and KPI computation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from agent.domain.models import LineComparison, RuleFinding

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
RATE_TOLERANCE_PCT = 2.0
FINANCE_THRESHOLD_USD = 2500.0
CFO_THRESHOLD_USD = 10000.0


def load_reference_data() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    po_path = DATA_DIR / "purchase_orders.json"
    grn_path = DATA_DIR / "goods_receipts.json"
    pos = json.loads(po_path.read_text(encoding="utf-8")) if po_path.exists() else []
    grns = json.loads(grn_path.read_text(encoding="utf-8")) if grn_path.exists() else []
    return (
        {p["po_number"]: p for p in pos},
        {g["grn_number"]: g for g in grns},
    )


def _compute_line_comparisons(
    record: Dict[str, Any],
    po: Optional[Dict[str, Any]],
    grn: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    raw_lines = record.get("line_items") or []
    if isinstance(raw_lines, str):
        raw_lines = json.loads(raw_lines) if raw_lines.strip() else []

    po_lines = {l["sku"]: l for l in (po.get("lines", []) if po else [])}
    grn_lines = {l["sku"]: l for l in (grn.get("lines", []) if grn else [])}

    comparisons: List[Dict[str, Any]] = []
    for line in raw_lines:
        sku = str(line.get("sku") or "")
        desc = str(line.get("description") or sku)
        qty_inv = float(line.get("qty_invoiced") or 0.0)
        price_inv = float(line.get("unit_price_usd") or 0.0)
        billed = round(qty_inv * price_inv, 2)

        po_line = po_lines.get(sku)
        grn_line = grn_lines.get(sku)
        po_price = float(po_line["unit_price_usd"]) if po_line else 0.0
        po_qty = float(po_line["qty_ordered"]) if po_line else 0.0
        grn_qty = float(grn_line["qty_received"]) if grn_line else 0.0

        if not po_line:
            expected = 0.0
            variance = billed
            line_status = "missing_po"
        else:
            matched_qty = grn_qty if grn_line else qty_inv
            expected = round(min(qty_inv, matched_qty) * po_price, 2)
            variance = round(billed - expected, 2)
            rate_diff_pct = abs(price_inv - po_price) / po_price * 100.0 if po_price > 0 else 0.0
            if grn_line and qty_inv > grn_qty:
                line_status = "qty_mismatch"
            elif rate_diff_pct > RATE_TOLERANCE_PCT:
                line_status = "rate_variance"
            else:
                line_status = "matched"

        comparisons.append(
            LineComparison(
                sku=sku,
                description=desc,
                qty_invoiced=qty_inv,
                unit_price_usd=price_inv,
                billed_usd=billed,
                po_unit_price_usd=po_price,
                po_qty_ordered=po_qty,
                grn_qty_received=grn_qty,
                expected_usd=expected,
                variance_usd=variance,
                status=line_status,
            ).to_dict()
        )
    return comparisons


def _find_duplicate_ids(record: Dict[str, Any], all_records: List[Dict[str, Any]]) -> List[str]:
    rec_id = str(record.get("id") or "")
    vendor = str(record.get("vendor") or "").strip().lower()
    po_num = str(record.get("po_number") or "").strip().lower()
    period = str(record.get("period") or "").strip().lower()
    billed = round(float(record.get("billed_usd") or record.get("metric_value") or 0.0), 2)
    if not vendor or billed <= 0:
        return []
    dups: List[str] = []
    for other in all_records:
        oid = str(other.get("id") or "")
        if oid == rec_id:
            continue
        if (
            str(other.get("vendor") or "").strip().lower() == vendor
            and str(other.get("po_number") or "").strip().lower() == po_num
            and str(other.get("period") or "").strip().lower() == period
            and round(float(other.get("billed_usd") or other.get("metric_value") or 0.0), 2) == billed
        ):
            dups.append(oid)
    return sorted(dups)


def _approval_tier(billed: float, has_critical: bool) -> str:
    if billed >= CFO_THRESHOLD_USD or has_critical:
        return "CFO / VP Finance"
    if billed > FINANCE_THRESHOLD_USD:
        return "Finance Manager"
    return "Auto-Clear"


def _build_draft_memo(record: Dict[str, Any], findings: List[RuleFinding], variance_usd: float) -> str:
    stored = str(record.get("draft_memo") or "").strip()
    if stored:
        return stored
    vendor = record.get("vendor") or "Vendor"
    inv_id = record.get("id") or "INV"
    billed = float(record.get("billed_usd") or record.get("metric_value") or 0.0)
    actionable = [f for f in findings if f.severity in ("critical", "warning")]
    if not actionable:
        return (
            f"Invoice {inv_id} from {vendor} (${billed:,.2f}) passed deterministic 3-way matching "
            f"against {record.get('po_number') or 'PO'} and {record.get('grn_number') or 'GRN'} with $0.00 variance. "
            "Ready for payment approval."
        )
    bullets = "\n".join(f"- [{f.rule_id}] {f.title}: {f.detail}" for f in actionable)
    return (
        f"Subject: Review Required — Invoice {inv_id} (${billed:,.2f}, Variance ${variance_usd:,.2f})\n\n"
        f"Hello {vendor} Accounts Receivable,\n\n"
        f"During our 3-way AP audit of invoice {inv_id}, the following exception(s) were flagged:\n"
        f"{bullets}\n\n"
        "Please provide a revised invoice, supporting PO documentation, or credit memo before payment release.\n\n"
        "Regards,\nAccounts Payable Audit Team"
    )


def evaluate_invoice(
    record: Dict[str, Any],
    *,
    all_records: Optional[List[Dict[str, Any]]] = None,
    po_map: Optional[Dict[str, Dict[str, Any]]] = None,
    grn_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run complete deterministic 3-way audit for one invoice."""
    if po_map is None or grn_map is None:
        loaded_po, loaded_grn = load_reference_data()
        po_map = po_map if po_map is not None else loaded_po
        grn_map = grn_map if grn_map is not None else loaded_grn

    record_id = str(record.get("id") or "")
    po_number = str(record.get("po_number") or "").strip()
    grn_number = str(record.get("grn_number") or "").strip()
    billed = round(float(record.get("billed_usd") or record.get("metric_value") or 0.0), 2)
    status = str(record.get("status") or "open").lower()

    po = po_map.get(po_number) if po_number else None
    grn = grn_map.get(grn_number) if grn_number else None
    line_comps = _compute_line_comparisons(record, po, grn)
    expected_total = round(sum(float(c["expected_usd"]) for c in line_comps), 2) if line_comps else (billed if po else 0.0)
    variance_usd = round(billed - expected_total, 2) if po else billed
    variance_pct = round((variance_usd / expected_total) * 100.0, 1) if expected_total > 0 else (100.0 if variance_usd > 0 else 0.0)

    po_authorized = float(po["authorized_usd"]) if po else 0.0
    po_spent = float(po["spent_to_date_usd"]) if po else 0.0
    po_projected = round(po_spent + billed, 2)
    po_utilization_pct = round((po_projected / po_authorized) * 100.0, 1) if po_authorized > 0 else 0.0

    findings: List[RuleFinding] = []
    if status in ("approved", "resolved"):
        findings.append(
            RuleFinding(
                rule_id="RULE-AUTO-PASS",
                record_id=record_id,
                severity="ok",
                title=f"{record_id} cleared for payment",
                detail=f"Approved invoice (${billed:,.2f}) matched {po_number or 'PO'} within tolerance.",
                metric_value=billed,
                threshold=FINANCE_THRESHOLD_USD,
                recommended_action="none",
                evidence={"billed_usd": billed, "po_number": po_number},
            )
        )
    else:
        dups = _find_duplicate_ids(record, all_records or [])
        if dups:
            findings.append(
                RuleFinding(
                    rule_id="RULE-DUPLICATE-INV",
                    record_id=record_id,
                    severity="critical",
                    title=f"Duplicate billing matches {', '.join(dups)}",
                    detail=f"Same vendor, PO ({po_number}), period ({record.get('period')}), and total (${billed:,.2f}).",
                    metric_value=billed,
                    threshold=0.0,
                    recommended_action="dispute",
                    evidence={"duplicate_of": dups, "billed_usd": billed},
                )
            )

        if not po_number or po is None:
            findings.append(
                RuleFinding(
                    rule_id="RULE-MISSING-PO",
                    record_id=record_id,
                    severity="critical",
                    title="Missing or invalid Purchase Order",
                    detail=f"Invoice bills ${billed:,.2f} without a valid PO reference in ERP.",
                    metric_value=billed,
                    threshold=FINANCE_THRESHOLD_USD,
                    recommended_action="dispute",
                    evidence={"po_number": po_number or "NONE", "billed_usd": billed},
                )
            )

        for comp in line_comps:
            if comp["status"] == "qty_mismatch":
                findings.append(
                    RuleFinding(
                        rule_id="RULE-3WAY-QTY-MISMATCH",
                        record_id=record_id,
                        severity="critical",
                        title=f"Qty mismatch on {comp['sku']}",
                        detail=f"Invoiced {comp['qty_invoiced']:.0f} vs GRN received {comp['grn_qty_received']:.0f} (variance ${comp['variance_usd']:,.2f}).",
                        metric_value=comp["qty_invoiced"],
                        threshold=comp["grn_qty_received"],
                        recommended_action="dispute",
                        evidence=comp,
                    )
                )
            elif comp["status"] == "rate_variance":
                diff_pct = round(
                    abs(comp["unit_price_usd"] - comp["po_unit_price_usd"]) / max(0.01, comp["po_unit_price_usd"]) * 100.0,
                    1,
                )
                findings.append(
                    RuleFinding(
                        rule_id="RULE-RATE-VARIANCE",
                        record_id=record_id,
                        severity="warning" if diff_pct <= 15.0 else "critical",
                        title=f"Unit rate +{diff_pct:.1f}% above PO on {comp['sku']}",
                        detail=f"Billed ${comp['unit_price_usd']:,.2f} vs PO rate ${comp['po_unit_price_usd']:,.2f} (tolerance {RATE_TOLERANCE_PCT:.1f}%).",
                        metric_value=comp["unit_price_usd"],
                        threshold=comp["po_unit_price_usd"],
                        recommended_action="dispute",
                        evidence=comp,
                    )
                )

        if po and po_projected > po_authorized:
            findings.append(
                RuleFinding(
                    rule_id="RULE-PO-CAP-EXCEEDED",
                    record_id=record_id,
                    severity="critical",
                    title=f"{po_number} budget cap exceeded ({po_utilization_pct:.0f}%)",
                    detail=f"Projected spend ${po_projected:,.2f} (${po_spent:,.2f} prior + ${billed:,.2f}) exceeds ${po_authorized:,.2f} cap.",
                    metric_value=po_projected,
                    threshold=po_authorized,
                    recommended_action="request_revision",
                    evidence={"po_authorized_usd": po_authorized, "po_spent_usd": po_spent, "po_projected_usd": po_projected},
                )
            )

        if billed >= CFO_THRESHOLD_USD:
            findings.append(
                RuleFinding(
                    rule_id="RULE-CFO-THRESHOLD",
                    record_id=record_id,
                    severity="warning",
                    title=f"High-value invoice >= ${CFO_THRESHOLD_USD:,.0f} (CFO sign-off)",
                    detail=f"Total ${billed:,.2f} routes to CFO / VP Finance approval queue.",
                    metric_value=billed,
                    threshold=CFO_THRESHOLD_USD,
                    recommended_action="approve",
                    evidence={"billed_usd": billed, "threshold_usd": CFO_THRESHOLD_USD},
                )
            )
        elif billed > FINANCE_THRESHOLD_USD and not any(f.rule_id in ("RULE-MISSING-PO", "RULE-DUPLICATE-INV") for f in findings):
            findings.append(
                RuleFinding(
                    rule_id="RULE-FINANCE-THRESHOLD",
                    record_id=record_id,
                    severity="warning",
                    title=f"Invoice exceeds ${FINANCE_THRESHOLD_USD:,.0f} approval threshold",
                    detail=f"Total ${billed:,.2f} requires Finance Manager sign-off.",
                    metric_value=billed,
                    threshold=FINANCE_THRESHOLD_USD,
                    recommended_action="approve",
                    evidence={"billed_usd": billed, "threshold_usd": FINANCE_THRESHOLD_USD},
                )
            )

        if not findings:
            findings.append(
                RuleFinding(
                    rule_id="RULE-AUTO-PASS",
                    record_id=record_id,
                    severity="ok",
                    title="Clean 3-way match within tolerance",
                    detail=f"Matched {po_number} & {grn_number} (${billed:,.2f} <= ${FINANCE_THRESHOLD_USD:,.2f}).",
                    metric_value=billed,
                    threshold=FINANCE_THRESHOLD_USD,
                    recommended_action="approve",
                    evidence={"billed_usd": billed, "expected_usd": expected_total, "variance_usd": variance_usd},
                )
            )

    rank = {"critical": 3, "warning": 2, "ok": 1}
    primary = sorted(findings, key=lambda f: rank.get(f.severity, 0), reverse=True)[0]
    has_critical = any(f.severity == "critical" for f in findings)

    return {
        "primary": primary,
        "findings": [f.to_dict() for f in findings],
        "line_comparisons": line_comps,
        "billed_usd": billed,
        "expected_usd": expected_total,
        "variance_usd": variance_usd,
        "variance_pct": variance_pct,
        "po_authorized_usd": po_authorized,
        "po_utilization_pct": po_utilization_pct,
        "approval_tier": _approval_tier(billed, has_critical),
        "draft_memo": _build_draft_memo(record, findings, variance_usd),
    }


def evaluate_record(record: Dict[str, Any]) -> RuleFinding:
    return evaluate_invoice(record)["primary"]


def evaluate_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    po_map, grn_map = load_reference_data()
    return [evaluate_invoice(rec, all_records=records, po_map=po_map, grn_map=grn_map)["primary"].to_dict() for rec in records]


def compute_kpis(records: List[Dict[str, Any]], enriched: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    total = len(records)
    total_billed = sum(float(r.get("billed_usd", 0.0)) for r in enriched)
    flagged_variance = sum(
        max(0.0, float(r.get("variance_usd", 0.0)))
        for r in enriched
        if str(r.get("status", "")).lower() not in ("approved", "resolved")
    )
    pending = sum(1 for r in enriched if str(r.get("status", "")).lower() in ("flagged", "open", "revision_requested"))
    critical = sum(1 for r in enriched if r.get("severity") == "critical" and str(r.get("status", "")).lower() not in ("approved", "resolved"))
    clean_match = sum(1 for r in enriched if r.get("severity") == "ok")
    match_pct = round((clean_match / total) * 100.0, 1) if total > 0 else 100.0

    return [
        {
            "id": "total_billed",
            "label": "Total Billed",
            "value": f"${total_billed:,.0f}",
            "delta": f"{total} invoices",
            "tone": "neutral",
            "subtitle": "Active AP audit batch",
        },
        {
            "id": "flagged_variance",
            "label": "Flagged Variance",
            "value": f"${flagged_variance:,.0f}",
            "delta": f"{critical} critical",
            "tone": "danger" if critical > 0 else ("warning" if flagged_variance > 0 else "ok"),
            "subtitle": "Unapproved dollar exposure",
        },
        {
            "id": "pending_signoff",
            "label": "Pending Sign-Off",
            "value": str(pending),
            "delta": "Approval gate active",
            "tone": "warning" if pending > 0 else "ok",
            "subtitle": "Routed by PO & value tier",
        },
        {
            "id": "match_rate",
            "label": "3-Way Match Rate",
            "value": f"{match_pct:.1f}%",
            "delta": f"{clean_match}/{total} clean",
            "tone": "ok" if match_pct >= 70.0 else "warning",
            "subtitle": "0 LLM calls for variance math",
        },
    ]


def summarize_rule_breakdown(enriched: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_category: Dict[str, Dict[str, int]] = {}
    for rec in enriched:
        cat = str(rec.get("category") or "General")
        bucket = by_category.setdefault(cat, {"total": 0, "flagged": 0})
        bucket["total"] += 1
        if str(rec.get("status", "")).lower() in ("flagged", "disputed") or rec.get("severity") in ("critical", "warning"):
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
) -> Dict[str, Any]:
    po_map, grn_map = load_reference_data()
    enriched_records: List[Dict[str, Any]] = []
    primary_findings: List[Dict[str, Any]] = []

    for rec in records:
        audit = evaluate_invoice(rec, all_records=records, po_map=po_map, grn_map=grn_map)
        primary = audit["primary"]
        primary_findings.append(primary.to_dict())
        row = dict(rec)
        if isinstance(row.get("line_items"), str):
            row["line_items"] = json.loads(row["line_items"]) if row["line_items"].strip() else []
        row["findings"] = audit["findings"]
        row["line_comparisons"] = audit["line_comparisons"]
        row["billed_usd"] = audit["billed_usd"]
        row["expected_usd"] = audit["expected_usd"]
        row["variance_usd"] = audit["variance_usd"]
        row["variance_pct"] = audit["variance_pct"]
        row["po_authorized_usd"] = audit["po_authorized_usd"]
        row["po_utilization_pct"] = audit["po_utilization_pct"]
        row["approval_tier"] = audit["approval_tier"]
        row["draft_memo"] = audit["draft_memo"]
        row["rule_id"] = primary.rule_id
        row["rule_detail"] = primary.detail
        row["severity"] = primary.severity if str(row.get("status", "")).lower() not in ("approved", "resolved") else "ok"
        row["recommended_action"] = primary.recommended_action
        row["provenance"] = primary.provenance
        enriched_records.append(row)

    sev_rank = {"critical": 3, "warning": 2, "ok": 1}
    enriched_records.sort(key=lambda r: (-sev_rank.get(str(r.get("severity")), 0), -float(r.get("variance_usd", 0.0)), str(r.get("id", ""))))

    return {
        "status": "OK",
        "agent": agent_info,
        "kpis": compute_kpis(records, enriched_records),
        "records": enriched_records,
        "findings": primary_findings,
        "rule_breakdown": summarize_rule_breakdown(enriched_records),
        "trend_series": trend_series,
        "audit_log": audit_log,
        "runtime": runtime_info,
    }
