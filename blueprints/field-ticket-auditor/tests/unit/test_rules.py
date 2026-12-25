"""Unit tests covering every deterministic audit rule, clean pass, AFE math, and drafting fallback."""

from __future__ import annotations

import json
from pathlib import Path

from agent.domain.drafting import draft_ticket_communication
from agent.domain.rules import audit_all_tickets, compute_kpis

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


def _load_seed():
    tickets = json.loads((DATA_DIR / "field_tickets.json").read_text(encoding="utf-8"))["tickets"]
    msa_rates = []
    for v in json.loads((DATA_DIR / "msa_rate_sheet.json").read_text(encoding="utf-8"))["vendors"]:
        for r in v["rates"]:
            msa_rates.append(
                {
                    **r,
                    "vendor_id": v["vendor_id"],
                    "vendor_name": v["vendor_name"],
                    "msa_number": v["msa_number"],
                    "effective_from": v["effective_from"],
                    "effective_to": v["effective_to"],
                }
            )
    afe_budgets = json.loads((DATA_DIR / "afe_budgets.json").read_text(encoding="utf-8"))["budgets"]
    return tickets, msa_rates, afe_budgets


def test_seed_dataset_covers_all_anomaly_rules_and_clean_passes() -> None:
    tickets, msa_rates, afe_budgets = _load_seed()
    assert len(tickets) == 10

    audited, findings, afe_util = audit_all_tickets(tickets, msa_rates, afe_budgets)
    by_id = {t["ticket_id"]: t for t in audited}

    # Exact variance receipt invariant on every ticket
    for t in audited:
        line_billed = round(sum(li["billed_usd"] for li in t["line_items"]), 2)
        line_contract = round(sum(li["contract_usd"] for li in t["line_items"]), 2)
        assert t["billed_usd"] == line_billed
        assert t["contract_usd"] == line_contract
        assert t["variance_usd"] == round(line_billed - line_contract, 2)

    # FT-2026-8801: Rate overcharge on Workover Rig (+$2,100) + Crew Truck (+$480) = +$2,580
    t8801 = by_id["FT-2026-8801"]
    assert "RATE_OVERCHARGE" in t8801["anomaly_codes"]
    assert t8801["billed_usd"] == 17570.0
    assert t8801["contract_usd"] == 14990.0
    assert t8801["variance_usd"] == 2580.0
    assert t8801["clean_pass"] is False

    # FT-2026-8802: Original standby ticket is clean
    t8802 = by_id["FT-2026-8802"]
    assert t8802["clean_pass"] is True
    assert t8802["variance_usd"] == 0.0

    # FT-2026-8803: Duplicate standby billing referencing FT-2026-8802
    t8803 = by_id["FT-2026-8803"]
    assert "DUPLICATE_STANDBY_BILLING" in t8803["anomaly_codes"]
    assert t8803["variance_usd"] == 3200.0
    dup_line = next(li for li in t8803["line_items"] if li["rate_code"] == "EQ-STB-02")
    assert dup_line["evidence_ref"] == "FT-2026-8802"
    assert dup_line["contract_usd"] == 0.0

    # FT-2026-8804: Unapproved 2.0x overtime multiplier (MSA cap 1.5x)
    t8804 = by_id["FT-2026-8804"]
    assert "UNAPPROVED_OVERTIME_MULTIPLIER" in t8804["anomaly_codes"]
    assert t8804["billed_usd"] == 14200.0
    assert t8804["contract_usd"] == 12550.0
    assert t8804["variance_usd"] == 1650.0

    # FT-2026-8805: Wireline rate overcharge (setup +$650, mileage +$300 = +$950)
    t8805 = by_id["FT-2026-8805"]
    assert "RATE_OVERCHARGE" in t8805["anomaly_codes"]
    assert t8805["variance_usd"] == 950.0

    # FT-2026-8806: Mobilization cap breach (+$3,300) AND AFE-2026-438 breach
    t8806 = by_id["FT-2026-8806"]
    assert "MOBILIZATION_CAP_BREACH" in t8806["anomaly_codes"]
    assert "AFE_BUDGET_BREACH" in t8806["anomaly_codes"]
    assert t8806["variance_usd"] == 3300.0

    # FT-2026-8807: Clean line rates but flagged for AFE-2026-438 budget breach (>100%)
    t8807 = by_id["FT-2026-8807"]
    assert t8807["line_variance_usd"] == 0.0
    assert "AFE_BUDGET_BREACH" in t8807["anomaly_codes"]
    assert t8807["clean_pass"] is False

    # 4 clean pass tickets: 8802, 8808, 8809, 8810
    clean_ids = sorted(t["ticket_id"] for t in audited if t["clean_pass"])
    assert clean_ids == ["FT-2026-8802", "FT-2026-8808", "FT-2026-8809", "FT-2026-8810"]

    # Check AFE-2026-438 breach math: 68000 + 20500 + 11700 = 100200 / 95000 = 105.5%
    afe438 = next(a for a in afe_util if a["afe_id"] == "AFE-2026-438")
    assert afe438["status"] == "breach"
    assert afe438["projected_total_usd"] == 100200.0
    assert afe438["utilization_pct"] == 105.5

    # KPIs reflect exact totals
    kpis = {k["id"]: k for k in compute_kpis(audited, afe_util)}
    assert kpis["clean_pass_rate"]["value"] == "40.0%"
    assert kpis["flagged_variance"]["value"] == "$11,680.00"
    assert len(findings) >= 8


def test_disputed_ticket_excluded_from_afe_exposure() -> None:
    tickets, msa_rates, afe_budgets = _load_seed()
    for t in tickets:
        if t["ticket_id"] == "FT-2026-8806":
            t["workflow_status"] = "disputed"

    _, _, afe_util = audit_all_tickets(tickets, msa_rates, afe_budgets)
    afe438 = next(a for a in afe_util if a["afe_id"] == "AFE-2026-438")
    # 68000 + 11700 = 79700 / 95000 = 83.9% -> ok
    assert afe438["disputed_tickets_usd"] == 20500.0
    assert afe438["projected_total_usd"] == 79700.0
    assert afe438["status"] == "ok"


def test_deterministic_drafting_fallback_without_llm_key(monkeypatch) -> None:
    monkeypatch.delenv("VALQORA_GATEWAY_URL", raising=False)
    monkeypatch.delenv("VALQORA_GATEWAY_API_KEY", raising=False)

    tickets, msa_rates, afe_budgets = _load_seed()
    audited, _, _ = audit_all_tickets(tickets, msa_rates, afe_budgets)
    t8803 = next(t for t in audited if t["ticket_id"] == "FT-2026-8803")

    dispute = draft_ticket_communication(t8803, kind="dispute")
    assert dispute["provenance"] == "deterministic"
    assert "FT-2026-8803" in dispute["subject"]
    assert "FT-2026-8802" in dispute["body"]
    assert "$3,200.00" in dispute["body"]

    summary = draft_ticket_communication(t8803, kind="summary")
    assert summary["provenance"] == "deterministic"
    assert "DUPLICATE_STANDBY" in summary["body"] or "Duplicate standby" in summary["body"]


def test_uncontracted_rate_code_flagged() -> None:
    _, msa_rates, afe_budgets = _load_seed()
    custom_ticket = {
        "ticket_id": "FT-2026-9999",
        "vendor_id": "VND-PWS",
        "vendor_name": "Permian Well Services LLC",
        "msa_number": "MSA-2026-014",
        "afe_id": "AFE-2026-451",
        "po_number": "PO-88451",
        "well_name": "Pecos Ridge 09-3H",
        "service_date": "2026-11-25",
        "submitted_at": "2026-11-25T12:00:00Z",
        "field_signer": "Test Signer",
        "work_summary": "Mystery line item",
        "workflow_status": "open",
        "line_items": [
            {
                "line_no": 1,
                "rate_code": "UNKNOWN-99",
                "description": "Unscheduled surcharge",
                "qty": 1.0,
                "unit": "job",
                "multiplier": 1.0,
                "billed_rate_usd": 750.0,
                "ot_preapproved": False,
            }
        ],
    }
    audited, _, _ = audit_all_tickets([custom_ticket], msa_rates, afe_budgets)
    assert "UNCONTRACTED_RATE_CODE" in audited[0]["anomaly_codes"]
    assert audited[0]["variance_usd"] == 750.0
