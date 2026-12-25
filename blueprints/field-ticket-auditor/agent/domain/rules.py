"""Deterministic 0-LLM audit engine for field tickets vs. MSA rate sheets and AFE/PO caps."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from agent.domain.models import AfeUtilization, AuditedLineItem, AuditedTicket, AuditFinding


def _money(value: float) -> float:
    return round(float(value) + 1e-12, 2)


def _severity_rank(sev: str) -> int:
    return {"ok": 0, "warning": 1, "critical": 2}.get(sev, 0)


def _max_severity(a: str, b: str) -> str:
    return a if _severity_rank(a) >= _severity_rank(b) else b


def _index_rates(msa_rates: List[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, Any]]:
    return {(str(r["vendor_id"]), str(r["rate_code"])): r for r in msa_rates}


def _compute_afe_utilization_map(
    tickets: List[Dict[str, Any]],
    afe_budgets: List[Dict[str, Any]],
    ticket_billed_totals: Dict[str, float],
) -> Dict[str, AfeUtilization]:
    active_by_afe: Dict[str, float] = {}
    disputed_by_afe: Dict[str, float] = {}
    count_by_afe: Dict[str, int] = {}

    for t in tickets:
        afe_id = str(t["afe_id"])
        billed = ticket_billed_totals.get(t["ticket_id"], 0.0)
        count_by_afe[afe_id] = count_by_afe.get(afe_id, 0) + 1
        if str(t.get("workflow_status", "")).lower() == "disputed":
            disputed_by_afe[afe_id] = _money(disputed_by_afe.get(afe_id, 0.0) + billed)
        else:
            active_by_afe[afe_id] = _money(active_by_afe.get(afe_id, 0.0) + billed)

    out: Dict[str, AfeUtilization] = {}
    for b in afe_budgets:
        afe_id = str(b["afe_id"])
        cap = _money(float(b["budget_cap_usd"]))
        prior = _money(float(b["prior_committed_usd"]))
        active_amt = _money(active_by_afe.get(afe_id, 0.0))
        disputed_amt = _money(disputed_by_afe.get(afe_id, 0.0))
        projected = _money(prior + active_amt)
        remaining = _money(cap - projected)
        util_pct = round((projected / cap) * 100.0, 1) if cap > 0 else 0.0
        warn_pct = float(b.get("warning_threshold_pct", 85.0))

        if projected > cap + 0.005:
            status = "breach"
        elif util_pct >= warn_pct:
            status = "warning"
        else:
            status = "ok"

        out[afe_id] = AfeUtilization(
            afe_id=afe_id,
            po_number=str(b["po_number"]),
            well_name=str(b["well_name"]),
            district=str(b["district"]),
            description=str(b["description"]),
            budget_cap_usd=cap,
            prior_committed_usd=prior,
            active_tickets_usd=active_amt,
            disputed_tickets_usd=disputed_amt,
            projected_total_usd=projected,
            remaining_usd=remaining,
            utilization_pct=util_pct,
            warning_threshold_pct=warn_pct,
            approver_role=str(b["approver_role"]),
            status=status,
            ticket_count=count_by_afe.get(afe_id, 0),
        )
    return out


def _badge_label(rule_id: str, evidence_ref: str = "") -> str:
    labels = {
        "RATE_OVERCHARGE": "Rate Overcharge",
        "DUPLICATE_STANDBY_BILLING": f"Duplicate Standby · ref {evidence_ref}" if evidence_ref else "Duplicate Standby",
        "UNAPPROVED_OVERTIME_MULTIPLIER": "Unapproved OT Multiplier",
        "MOBILIZATION_CAP_BREACH": "Mobilization Cap Breach",
        "UNCONTRACTED_RATE_CODE": "Uncontracted Rate Code",
        "AFE_BUDGET_BREACH": "AFE Cap Breach (>100%)",
        "AFE_BUDGET_WARNING": "AFE Warning (>=85%)",
        "CLEAN_PASS": "Clean Pass · MSA Verified",
    }
    return labels.get(rule_id, rule_id.replace("_", " ").title())


def audit_all_tickets(
    tickets: List[Dict[str, Any]],
    msa_rates: List[Dict[str, Any]],
    afe_budgets: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Run all deterministic 0-LLM audit rules across tickets, MSA rate sheets, and AFE/PO caps.
    Returns `(audited_tickets, all_findings, afe_utilization_list)`.
    """
    rate_idx = _index_rates(msa_rates)
    sorted_tickets = sorted(
        tickets,
        key=lambda x: (str(x.get("service_date", "")), str(x.get("submitted_at", "")), str(x.get("ticket_id", ""))),
    )

    # First pass: compute exact billed totals per ticket for AFE cumulative exposure.
    ticket_billed_totals: Dict[str, float] = {}
    for t in sorted_tickets:
        total = 0.0
        for line in t.get("line_items", []):
            qty = float(line.get("qty", 0.0))
            mult = float(line.get("multiplier", 1.0))
            rate = float(line.get("billed_rate_usd", 0.0))
            total += qty * mult * rate
        ticket_billed_totals[str(t["ticket_id"])] = _money(total)

    afe_map = _compute_afe_utilization_map(sorted_tickets, afe_budgets, ticket_billed_totals)

    # Track first standby charge seen per (vendor_id, well_name, service_date, rate_code).
    standby_seen: Dict[Tuple[str, str, str, str], str] = {}

    audited_tickets: List[Dict[str, Any]] = []
    all_findings: List[Dict[str, Any]] = []

    for t in sorted_tickets:
        tid = str(t["ticket_id"])
        vendor_id = str(t["vendor_id"])
        well_name = str(t["well_name"])
        service_date = str(t["service_date"])
        afe_id = str(t["afe_id"])

        ticket_lines: List[AuditedLineItem] = []
        ticket_findings: List[AuditFinding] = []
        ticket_billed = 0.0
        ticket_contract = 0.0
        ticket_sev = "ok"

        for raw_line in t.get("line_items", []):
            line_no = int(raw_line["line_no"])
            rate_code = str(raw_line["rate_code"])
            desc = str(raw_line["description"])
            qty = float(raw_line["qty"])
            unit = str(raw_line["unit"])
            mult = float(raw_line.get("multiplier", 1.0))
            billed_rate = _money(float(raw_line["billed_rate_usd"]))
            ot_preapproved = bool(raw_line.get("ot_preapproved"))

            billed_amt = _money(qty * mult * billed_rate)
            rate_rule = rate_idx.get((vendor_id, rate_code))

            line_rule_id = "CLEAN_PASS"
            line_sev = "ok"
            evidence_ref = ""
            note = "Matches contracted MSA rate schedule."

            if rate_rule is None:
                category = "uncontracted"
                contract_rate = 0.0
                max_ot = 1.0
                flat_cap: Optional[float] = None
                clause_ref = "MSA Schedule Missing"
                contract_amt = 0.0
                line_rule_id = "UNCONTRACTED_RATE_CODE"
                line_sev = "critical"
                note = f"Rate code {rate_code} is not present in active MSA {t['msa_number']}."
                ticket_findings.append(
                    AuditFinding(
                        rule_id=line_rule_id,
                        ticket_id=tid,
                        line_no=line_no,
                        severity=line_sev,
                        title=f"Uncontracted rate code {rate_code}",
                        detail=note,
                        billed_usd=billed_amt,
                        contract_usd=contract_amt,
                        variance_usd=_money(billed_amt - contract_amt),
                        clause_ref=clause_ref,
                        recommended_action="Request written rate addendum or reject line.",
                    )
                )
            else:
                category = str(rate_rule["category"])
                contract_rate = _money(float(rate_rule["contract_rate_usd"]))
                max_ot = float(rate_rule.get("max_ot_multiplier", 1.0))
                flat_cap = float(rate_rule["flat_cap_usd"]) if rate_rule.get("flat_cap_usd") is not None else None
                clause_ref = str(rate_rule["clause_ref"])

                contract_amt = _money(qty * min(mult, max_ot if not ot_preapproved else mult) * contract_rate)
                if flat_cap is not None:
                    contract_amt = _money(min(contract_amt, flat_cap))

                # Rule 1: Duplicate equipment standby on same vendor + well + date + rate code.
                if category == "equipment_standby":
                    dup_key = (vendor_id, well_name.lower(), service_date, rate_code)
                    if dup_key in standby_seen:
                        orig_tid = standby_seen[dup_key]
                        contract_amt = 0.0
                        line_rule_id = "DUPLICATE_STANDBY_BILLING"
                        line_sev = "critical"
                        evidence_ref = orig_tid
                        note = (
                            f"Duplicate standby charge on {well_name} for {service_date}; "
                            f"{rate_code} was already billed on {orig_tid}."
                        )
                        ticket_findings.append(
                            AuditFinding(
                                rule_id=line_rule_id,
                                ticket_id=tid,
                                line_no=line_no,
                                severity=line_sev,
                                title=f"Duplicate standby billing ({rate_code})",
                                detail=note,
                                billed_usd=billed_amt,
                                contract_usd=0.0,
                                variance_usd=billed_amt,
                                clause_ref=clause_ref,
                                evidence_ref=orig_tid,
                                recommended_action=f"Dispute duplicate standby charge citing {orig_tid}.",
                            )
                        )
                    else:
                        standby_seen[dup_key] = tid

                # Rule 2: Mobilization flat cap breach.
                elif flat_cap is not None and billed_amt > flat_cap + 0.005:
                    line_rule_id = "MOBILIZATION_CAP_BREACH"
                    line_sev = "critical"
                    variance_amt = _money(billed_amt - flat_cap)
                    note = (
                        f"Mobilization billed at ${billed_amt:,.2f} exceeds MSA flat cap "
                        f"of ${flat_cap:,.2f} ({clause_ref}) by ${variance_amt:,.2f}."
                    )
                    ticket_findings.append(
                        AuditFinding(
                            rule_id=line_rule_id,
                            ticket_id=tid,
                            line_no=line_no,
                            severity=line_sev,
                            title=f"Mobilization cap breach ({rate_code})",
                            detail=note,
                            billed_usd=billed_amt,
                            contract_usd=flat_cap,
                            variance_usd=variance_amt,
                            clause_ref=clause_ref,
                            recommended_action="Dispute excess above contracted flat mobilization cap.",
                        )
                    )

                # Rule 3: Unapproved overtime multiplier above MSA cap.
                elif mult > max_ot + 0.001 and not ot_preapproved:
                    line_rule_id = "UNAPPROVED_OVERTIME_MULTIPLIER"
                    line_sev = "warning"
                    variance_amt = _money(billed_amt - contract_amt)
                    note = (
                        f"Overtime multiplier {mult:.1f}x exceeds MSA cap {max_ot:.1f}x "
                        f"without pre-approval ({clause_ref}); excess ${variance_amt:,.2f}."
                    )
                    ticket_findings.append(
                        AuditFinding(
                            rule_id=line_rule_id,
                            ticket_id=tid,
                            line_no=line_no,
                            severity=line_sev,
                            title=f"Unapproved OT multiplier ({mult:.1f}x > {max_ot:.1f}x)",
                            detail=note,
                            billed_usd=billed_amt,
                            contract_usd=contract_amt,
                            variance_usd=variance_amt,
                            clause_ref=clause_ref,
                            recommended_action="Request revision to MSA multiplier cap or attach signed OT waiver.",
                        )
                    )

                # Rule 4: Rate overcharge above MSA schedule.
                elif billed_rate > contract_rate + 0.005:
                    line_rule_id = "RATE_OVERCHARGE"
                    variance_amt = _money(billed_amt - contract_amt)
                    line_sev = "critical" if variance_amt >= 1500.0 else "warning"
                    note = (
                        f"Billed ${billed_rate:,.2f}/{unit} exceeds contracted "
                        f"${contract_rate:,.2f}/{unit} ({clause_ref}); variance +${variance_amt:,.2f}."
                    )
                    ticket_findings.append(
                        AuditFinding(
                            rule_id=line_rule_id,
                            ticket_id=tid,
                            line_no=line_no,
                            severity=line_sev,
                            title=f"Rate overcharge on {rate_code}",
                            detail=note,
                            billed_usd=billed_amt,
                            contract_usd=contract_amt,
                            variance_usd=variance_amt,
                            clause_ref=clause_ref,
                            recommended_action="Dispute line variance and request re-issued ticket at MSA rate.",
                        )
                    )

            line_var = _money(billed_amt - contract_amt)
            ticket_billed = _money(ticket_billed + billed_amt)
            ticket_contract = _money(ticket_contract + contract_amt)
            ticket_sev = _max_severity(ticket_sev, line_sev)

            ticket_lines.append(
                AuditedLineItem(
                    line_no=line_no,
                    rate_code=rate_code,
                    description=desc,
                    category=category,
                    qty=qty,
                    unit=unit,
                    multiplier=mult,
                    max_ot_multiplier=max_ot,
                    ot_preapproved=ot_preapproved,
                    billed_rate_usd=billed_rate,
                    contract_rate_usd=contract_rate,
                    flat_cap_usd=flat_cap,
                    clause_ref=clause_ref,
                    billed_usd=billed_amt,
                    contract_usd=contract_amt,
                    variance_usd=line_var,
                    rule_id=line_rule_id,
                    severity=line_sev,
                    evidence_ref=evidence_ref,
                    note=note,
                )
            )

        line_variance = _money(ticket_billed - ticket_contract)

        # Rule 5: AFE / PO cumulative budget threshold check.
        afe = afe_map.get(afe_id)
        afe_dict = afe.to_dict() if afe else {}
        if afe and str(t.get("workflow_status", "")).lower() != "disputed":
            if afe.status == "breach":
                overage = _money(afe.projected_total_usd - afe.budget_cap_usd)
                ticket_sev = _max_severity(ticket_sev, "critical")
                ticket_findings.append(
                    AuditFinding(
                        rule_id="AFE_BUDGET_BREACH",
                        ticket_id=tid,
                        line_no=None,
                        severity="critical",
                        title=f"AFE {afe.afe_id} cap breached ({afe.utilization_pct:.1f}%)",
                        detail=(
                            f"Cumulative exposure ${afe.projected_total_usd:,.2f} exceeds "
                            f"{afe.afe_id} ({afe.po_number}) cap of ${afe.budget_cap_usd:,.2f} by ${overage:,.2f}."
                        ),
                        billed_usd=ticket_billed,
                        contract_usd=ticket_contract,
                        variance_usd=line_variance,
                        clause_ref=f"{afe.afe_id} / {afe.po_number}",
                        evidence_ref=afe.afe_id,
                        recommended_action=f"Escalate to {afe.approver_role} for supplemental AFE authorization.",
                    )
                )
            elif afe.status == "warning":
                ticket_sev = _max_severity(ticket_sev, "warning")
                ticket_findings.append(
                    AuditFinding(
                        rule_id="AFE_BUDGET_WARNING",
                        ticket_id=tid,
                        line_no=None,
                        severity="warning",
                        title=f"AFE {afe.afe_id} nearing cap ({afe.utilization_pct:.1f}%)",
                        detail=(
                            f"Cumulative exposure ${afe.projected_total_usd:,.2f} exceeds "
                            f"{afe.warning_threshold_pct:.0f}% warning threshold of ${afe.budget_cap_usd:,.2f}."
                        ),
                        billed_usd=ticket_billed,
                        contract_usd=ticket_contract,
                        variance_usd=line_variance,
                        clause_ref=f"{afe.afe_id} / {afe.po_number}",
                        evidence_ref=afe.afe_id,
                        recommended_action=f"Notify {afe.approver_role} before approving additional tickets.",
                    )
                )

        anomaly_codes: List[str] = []
        evidence_badges: List[Dict[str, str]] = []
        seen_badge_keys = set()

        for f in ticket_findings:
            if f.rule_id not in anomaly_codes:
                anomaly_codes.append(f.rule_id)
            bkey = (f.rule_id, f.evidence_ref)
            if bkey not in seen_badge_keys:
                seen_badge_keys.add(bkey)
                evidence_badges.append(
                    {
                        "rule_id": f.rule_id,
                        "label": _badge_label(f.rule_id, f.evidence_ref),
                        "severity": f.severity,
                        "evidence_ref": f.evidence_ref,
                    }
                )

        clean_pass = len(ticket_findings) == 0
        if clean_pass:
            primary_rule_id = "CLEAN_PASS"
            recommended_action = "Ready for routine approval — exact MSA match and within AFE cap."
            evidence_badges.append(
                {
                    "rule_id": "CLEAN_PASS",
                    "label": _badge_label("CLEAN_PASS"),
                    "severity": "ok",
                    "evidence_ref": str(t["msa_number"]),
                }
            )
        else:
            top = max(ticket_findings, key=lambda x: (_severity_rank(x.severity), x.variance_usd))
            primary_rule_id = top.rule_id
            recommended_action = top.recommended_action

        audited = AuditedTicket(
            ticket_id=tid,
            vendor_id=vendor_id,
            vendor_name=str(t["vendor_name"]),
            msa_number=str(t["msa_number"]),
            afe_id=afe_id,
            po_number=str(t["po_number"]),
            well_name=well_name,
            service_date=service_date,
            submitted_at=str(t["submitted_at"]),
            field_signer=str(t["field_signer"]),
            work_summary=str(t["work_summary"]),
            workflow_status=str(t["workflow_status"]),
            updated_at=str(t.get("updated_at") or t["submitted_at"]),
            billed_usd=ticket_billed,
            contract_usd=ticket_contract,
            variance_usd=line_variance,
            line_variance_usd=line_variance,
            clean_pass=clean_pass,
            severity=ticket_sev,
            primary_rule_id=primary_rule_id,
            anomaly_codes=anomaly_codes,
            evidence_badges=evidence_badges,
            recommended_action=recommended_action,
            line_items=[li.to_dict() for li in ticket_lines],
            findings=[f.to_dict() for f in ticket_findings],
            afe_utilization=afe_dict,
        )
        audited_tickets.append(audited.to_dict())
        all_findings.extend(f.to_dict() for f in ticket_findings)

    afe_list = [a.to_dict() for a in afe_map.values()]
    return audited_tickets, all_findings, afe_list


def compute_kpis(
    audited_tickets: List[Dict[str, Any]],
    afe_utilization: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    total_count = len(audited_tickets)
    total_billed = _money(sum(float(t["billed_usd"]) for t in audited_tickets))
    total_contract = _money(sum(float(t["contract_usd"]) for t in audited_tickets))
    flagged_variance = _money(
        sum(float(t["variance_usd"]) for t in audited_tickets if float(t["variance_usd"]) > 0)
    )
    flagged_tickets = [t for t in audited_tickets if not t["clean_pass"]]
    pending_tickets = [
        t for t in audited_tickets if str(t["workflow_status"]).lower() in ("open", "flagged", "revision_requested")
    ]
    clean_tickets = [t for t in audited_tickets if t["clean_pass"]]
    clean_pct = round((len(clean_tickets) / total_count) * 100.0, 1) if total_count else 0.0
    breach_afes = sum(1 for a in afe_utilization if a["status"] == "breach")
    disputed_variance = _money(
        sum(float(t["variance_usd"]) for t in audited_tickets if str(t["workflow_status"]).lower() == "disputed")
    )

    return [
        {
            "id": "total_billed",
            "label": "Total Billed",
            "value": f"${total_billed:,.2f}",
            "delta": f"{total_count} tickets · ${total_contract:,.0f} MSA",
            "tone": "neutral",
            "subtitle": "Gross ticket spend",
        },
        {
            "id": "flagged_variance",
            "label": "Flagged Variance",
            "value": f"${flagged_variance:,.2f}",
            "delta": f"{len(flagged_tickets)} flagged · {breach_afes} AFE breach" if breach_afes else f"{len(flagged_tickets)} flagged",
            "tone": "danger" if flagged_variance > 0 else "ok",
            "subtitle": f"${disputed_variance:,.0f} disputed" if disputed_variance > 0 else "Recoverable variance",
        },
        {
            "id": "pending_signoff",
            "label": "Pending Sign-Off",
            "value": str(len(pending_tickets)),
            "delta": f"{len(audited_tickets) - len(pending_tickets)} resolved",
            "tone": "warning" if len(pending_tickets) > 0 else "ok",
            "subtitle": "Awaiting HITL review",
        },
        {
            "id": "clean_pass_rate",
            "label": "Clean Pass Rate",
            "value": f"{clean_pct:.1f}%",
            "delta": f"{len(clean_tickets)} of {total_count} clean",
            "tone": "ok" if clean_pct >= 50.0 else "neutral",
            "subtitle": "MSA & AFE verified",
        },
    ]


def build_overview_snapshot(
    *,
    tickets: List[Dict[str, Any]],
    msa_rates: List[Dict[str, Any]],
    afe_budgets: List[Dict[str, Any]],
    audit_log: List[Dict[str, Any]],
    drafts: List[Dict[str, Any]],
    runtime_info: Dict[str, Any],
    agent_info: Dict[str, Any],
) -> Dict[str, Any]:
    audited_tickets, findings, afe_utilization = audit_all_tickets(tickets, msa_rates, afe_budgets)
    kpis = compute_kpis(audited_tickets, afe_utilization)

    rule_counts: Dict[str, Dict[str, Any]] = {}
    for f in findings:
        rid = f["rule_id"]
        entry = rule_counts.setdefault(
            rid,
            {"rule_id": rid, "label": _badge_label(rid), "count": 0, "severity": f["severity"], "variance_usd": 0.0},
        )
        entry["count"] += 1
        entry["variance_usd"] = _money(entry["variance_usd"] + float(f["variance_usd"]))

    return {
        "status": "OK",
        "agent": agent_info,
        "kpis": kpis,
        "tickets": audited_tickets,
        "findings": findings,
        "rule_breakdown": sorted(rule_counts.values(), key=lambda x: (-x["count"], -x["variance_usd"])),
        "afe_budgets": afe_utilization,
        "msa_rates": msa_rates,
        "audit_log": audit_log,
        "drafts": drafts,
        "runtime": runtime_info,
    }
