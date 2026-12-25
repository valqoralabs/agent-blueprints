"""Optional LLM-assisted dispute letter & supervisor summary drafting with deterministic fallback."""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple


def _build_deterministic_dispute_letter(ticket: Dict[str, Any]) -> Tuple[str, str]:
    tid = ticket["ticket_id"]
    vendor = ticket["vendor_name"]
    msa = ticket["msa_number"]
    well = ticket["well_name"]
    svc_date = ticket["service_date"]
    afe_id = ticket["afe_id"]
    po = ticket["po_number"]
    billed = float(ticket["billed_usd"])
    contract = float(ticket["contract_usd"])
    variance = float(ticket["variance_usd"])

    subject = f"Formal Billing Dispute — Field Ticket {tid} ({msa} / {well})"
    findings = ticket.get("findings") or []

    lines = [
        f"To: Billing & Accounts Receivable, {vendor}",
        f"Subject: {subject}",
        f"Reference: Ticket {tid} | Service Date {svc_date} | Well {well} | {afe_id} / {po}",
        "",
        f"Following automated and supervisory audit against Master Service Agreement {msa}, "
        f"we are placing Field Ticket {tid} under formal dispute prior to payment release.",
        "",
        "Variance Receipt Summary:",
        f"- Total Billed Amount:   ${billed:,.2f}",
        f"- Contracted MSA Amount: ${contract:,.2f}",
        f"- Disputed Variance:     ${variance:,.2f}",
        "",
        "Itemized Audit Findings:",
    ]

    if not findings:
        lines.append("- No MSA rate or AFE budget discrepancies were detected on this ticket.")
    else:
        for idx, f in enumerate(findings, start=1):
            line_tag = f"Line {f['line_no']}" if f.get("line_no") is not None else "AFE Level"
            ev = f" [Evidence: {f['evidence_ref']}]" if f.get("evidence_ref") else ""
            lines.append(
                f"{idx}. [{line_tag} · {f['rule_id']}] {f['title']} ({f['clause_ref']}){ev}"
            )
            lines.append(
                f"   Billed ${float(f['billed_usd']):,.2f} vs Contract ${float(f['contract_usd']):,.2f} "
                f"(Variance: ${float(f['variance_usd']):,.2f}). {f['detail']}"
            )

    lines.extend(
        [
            "",
            "Requested Remediation:",
            f"Please issue a revised field ticket aligned with {msa} rate terms (or attach signed "
            "written variance / overtime pre-approval documentation) within five (5) business days.",
            "Payment for the undisputed portion will remain on hold until the revised ticket is verified.",
            "",
            "Regards,",
            "Operations Invoice Audit Desk",
        ]
    )
    return subject, "\n".join(lines)


def _build_deterministic_supervisor_summary(ticket: Dict[str, Any]) -> Tuple[str, str]:
    tid = ticket["ticket_id"]
    vendor = ticket["vendor_name"]
    well = ticket["well_name"]
    afe = ticket.get("afe_utilization") or {}
    billed = float(ticket["billed_usd"])
    contract = float(ticket["contract_usd"])
    variance = float(ticket["variance_usd"])
    findings = ticket.get("findings") or []

    subject = f"Supervisor Audit Brief — {tid} ({vendor} · {well})"
    status_label = "CLEAN PASS" if ticket.get("clean_pass") else f"FLAGGED ({ticket.get('severity', 'warning').upper()})"
    lines = [
        f"Audit Status: {status_label}",
        f"Ticket: {tid} | Vendor: {vendor} ({ticket['msa_number']}) | Date: {ticket['service_date']}",
        f"Well / AFE: {well} · {ticket['afe_id']} / {ticket['po_number']}",
        f"Dollar Receipt: Billed ${billed:,.2f} | Contract ${contract:,.2f} | Variance ${variance:,.2f}",
    ]
    if afe:
        lines.append(
            f"AFE Exposure: ${float(afe.get('projected_total_usd', 0.0)):,.2f} / "
            f"${float(afe.get('budget_cap_usd', 0.0)):,.2f} ({float(afe.get('utilization_pct', 0.0)):.1f}%)"
        )
    lines.append("")
    if not findings:
        lines.append("Summary: All billed line items match contracted MSA rates with no duplicate charges or AFE breach.")
    else:
        lines.append(f"Summary: {len(findings)} audit finding(s) require supervisor review before payment release:")
        for f in findings:
            lines.append(f"- {f['title']}: {f['detail']}")
    lines.append("")
    lines.append(f"Recommended Action: {ticket.get('recommended_action', 'Review and confirm decision.')}")
    return subject, "\n".join(lines)


def _llm_configured() -> bool:
    return bool(
        (os.getenv("VALQORA_GATEWAY_URL") or "").strip()
        and (os.getenv("VALQORA_GATEWAY_API_KEY") or os.getenv("VALQORA_API_KEY") or "").strip()
    )


def draft_ticket_communication(
    ticket: Dict[str, Any],
    *,
    kind: str = "dispute",
    model: str = "Qwen/Qwen3.8-27B",
) -> Dict[str, Any]:
    """
    Generate a dispute letter or supervisor summary for an audited ticket.
    Uses Valqora GatewayClient when configured, falling back deterministically otherwise.
    """
    norm_kind = (kind or "dispute").strip().lower()
    if norm_kind not in ("dispute", "summary"):
        norm_kind = "dispute"

    det_subject, det_body = (
        _build_deterministic_dispute_letter(ticket)
        if norm_kind == "dispute"
        else _build_deterministic_supervisor_summary(ticket)
    )

    if _llm_configured():
        try:
            from valqora.client import GatewayClient

            instruction = (
                "Draft a concise, formal vendor billing dispute letter using ONLY the verified dollar figures "
                "and MSA clause references below. Do not invent facts or amounts."
                if norm_kind == "dispute"
                else "Draft a crisp 1-paragraph supervisor audit decision brief using ONLY the verified facts below."
            )
            client = GatewayClient()
            resp = client.chat_completion(
                model=model,
                messages=[
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": det_body},
                ],
                temperature=0.1,
            )
            choice = ((resp or {}).get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "").strip()
            if content:
                return {
                    "ticket_id": ticket["ticket_id"],
                    "kind": norm_kind,
                    "provenance": "llm-assisted",
                    "subject": det_subject,
                    "body": content,
                }
        except Exception:
            # Graceful deterministic fallback when gateway is unreachable or unconfigured.
            pass

    return {
        "ticket_id": ticket["ticket_id"],
        "kind": norm_kind,
        "provenance": "deterministic",
        "subject": det_subject,
        "body": det_body,
    }
