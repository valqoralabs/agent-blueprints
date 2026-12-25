"""Unit tests for deterministic 3-way PO/GRN/Invoice audit rules and approval gate."""

from pathlib import Path
import tempfile

import pytest

from agent.domain.actions import PolicyViolationError, execute_operator_action
from agent.domain.rules import compute_kpis, evaluate_invoice, load_reference_data
from infra.config import AgentConfig, DataConfig, RuntimeConfig
from infra.database import DatabaseAdapter


def test_three_way_match_anomaly_rules() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-inv-rules-"))
    cfg = RuntimeConfig(data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")))
    db = DatabaseAdapter(cfg)
    records = db.list_records()
    assert len(records) == 10
    po_map, grn_map = load_reference_data()

    def audit(inv_id: str):
        rec = db.get_record(inv_id)
        return evaluate_invoice(rec, all_records=records, po_map=po_map, grn_map=grn_map)

    # Missing PO
    a_8802 = audit("INV-2026-8802")
    assert any(f["rule_id"] == "RULE-MISSING-PO" for f in a_8802["findings"])
    assert a_8802["variance_usd"] == 4200.0
    assert a_8802["approval_tier"] == "CFO / VP Finance"

    # Rate variance
    a_8803 = audit("INV-2026-8803")
    assert any(f["rule_id"] == "RULE-RATE-VARIANCE" for f in a_8803["findings"])
    assert a_8803["variance_usd"] > 0

    # Duplicate invoice detection
    a_8808 = audit("INV-2026-8808")
    assert any(f["rule_id"] == "RULE-DUPLICATE-INV" for f in a_8808["findings"])

    # 3-way qty mismatch vs Goods Receipt
    a_8805 = audit("INV-2026-8805")
    assert any(f["rule_id"] == "RULE-3WAY-QTY-MISMATCH" for f in a_8805["findings"])
    assert a_8805["variance_usd"] == 1780.0

    # PO cap exceeded
    a_8806 = audit("INV-2026-8806")
    assert any(f["rule_id"] == "RULE-PO-CAP-EXCEEDED" for f in a_8806["findings"])

    # CFO threshold clean match
    a_8807 = audit("INV-2026-8807")
    assert any(f["rule_id"] == "RULE-CFO-THRESHOLD" for f in a_8807["findings"])
    assert a_8807["variance_usd"] == 0.0
    assert a_8807["approval_tier"] == "CFO / VP Finance"

    # Clean auto-pass
    a_8804 = audit("INV-2026-8804")
    assert a_8804["primary"].rule_id == "RULE-AUTO-PASS"
    assert a_8804["variance_usd"] == 0.0
    assert a_8804["approval_tier"] == "Auto-Clear"


def test_read_only_mode_blocks_mutations() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-inv-ro-"))
    cfg = RuntimeConfig(
        agent=AgentConfig(mode="read-only", name="Invoice Auditor", slug="invoice-approval-auditor"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")),
    )
    db = DatabaseAdapter(cfg)
    with pytest.raises(PolicyViolationError):
        execute_operator_action({"action": "approve", "record_id": "INV-2026-8802"}, db=db, config=cfg)

    assert any(entry["status"] == "blocked" for entry in db.get_audit_log())


def test_dispute_approve_memo_and_persistence_across_reload() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-inv-hitl-"))
    cfg = RuntimeConfig(
        agent=AgentConfig(mode="hitl-approval", name="Invoice Auditor", slug="invoice-approval-auditor"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")),
    )
    db = DatabaseAdapter(cfg)

    memo = "Please issue credit memo for 1 missing valve ($1,450) and 2 hrs ($330)."
    execute_operator_action(
        {"action": "save_draft", "record_id": "INV-2026-8805", "draft_memo": memo},
        db=db,
        config=cfg,
    )
    disputed = execute_operator_action(
        {"action": "dispute", "record_id": "INV-2026-8805", "note": "Variance $1,780 vs GRN-7704"},
        db=db,
        config=cfg,
    )
    assert disputed["new_status"] == "disputed"

    approved = execute_operator_action(
        {"action": "approve", "record_id": "INV-2026-8804", "note": "Auto-clear 3-way verified"},
        db=db,
        config=cfg,
    )
    assert approved["new_status"] == "approved"

    reloaded = DatabaseAdapter(cfg)
    assert reloaded.get_record("INV-2026-8805")["status"] == "disputed"
    assert reloaded.get_record("INV-2026-8805")["draft_memo"] == memo
    assert reloaded.get_record("INV-2026-8804")["status"] == "approved"
    assert len(reloaded.get_audit_log()) >= 3
