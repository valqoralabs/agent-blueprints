"""Unit tests for config loading, SQLite persistence across reload, and read-only SQL checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.domain.actions import execute_operator_action
from infra.config import load_config
from infra.database import DatabaseAdapter, reset_database_cache, validate_read_only_sql


def test_sqlite_persistence_survives_reload_and_records_audit_trail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "persisted_state.db"
    monkeypatch.setenv("STATE_DB_PATH", str(db_file))
    reset_database_cache()

    cfg = load_config()
    db1 = DatabaseAdapter(cfg)
    assert len(db1.list_tickets()) == 10
    assert len(db1.list_msa_rates()) == 16
    assert len(db1.list_afe_budgets()) == 4

    res_dispute = execute_operator_action(
        {"action": "dispute", "ticket_id": "FT-2026-8801", "note": "Overcharge above MSA-014 §4.1"},
        db=db1,
        config=cfg,
        verified_actor="lead.auditor@permian-demo.example",
    )
    assert res_dispute["new_status"] == "disputed"
    assert res_dispute["variance_usd"] == 2580.0

    res_rev = execute_operator_action(
        {"action": "request_revision", "ticket_id": "FT-2026-8804", "note": "Resubmit at 1.5x OT cap"},
        db=db1,
        config=cfg,
        verified_actor="lead.auditor@permian-demo.example",
    )
    assert res_rev["new_status"] == "revision_requested"

    db1.save_draft(
        ticket_id="FT-2026-8801",
        kind="dispute",
        provenance="deterministic",
        subject="Dispute FT-2026-8801",
        body="Body text",
        created_by="lead.auditor@permian-demo.example",
    )

    # Simulate process restart / reload by creating a brand new DatabaseAdapter on the same file.
    reset_database_cache()
    db2 = DatabaseAdapter(load_config())
    assert db2.get_ticket("FT-2026-8801")["workflow_status"] == "disputed"
    assert db2.get_ticket("FT-2026-8804")["workflow_status"] == "revision_requested"

    trail = db2.get_audit_trail(ticket_id="FT-2026-8801")
    assert len(trail) == 1
    assert trail[0]["actor"] == "lead.auditor@permian-demo.example"
    assert trail[0]["variance_usd"] == 2580.0
    assert len(db2.list_drafts(ticket_id="FT-2026-8801")) == 1


def test_dispute_and_revision_require_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATE_DB_PATH", str(tmp_path / "req.db"))
    cfg = load_config()
    db = DatabaseAdapter(cfg)
    with pytest.raises(ValueError, match="reviewer note"):
        execute_operator_action({"action": "dispute", "ticket_id": "FT-2026-8801"}, db=db, config=cfg)
    with pytest.raises(ValueError, match="reviewer note"):
        execute_operator_action({"action": "request_revision", "ticket_id": "FT-2026-8801"}, db=db, config=cfg)


def test_read_only_sql_validator_blocks_mutations() -> None:
    validate_read_only_sql("SELECT ticket_id, vendor_name FROM field_tickets LIMIT 5")
    for bad in (
        "DELETE FROM field_tickets",
        "UPDATE field_tickets SET workflow_status = 'approved'",
        "SELECT 1; DROP TABLE field_tickets",
    ):
        with pytest.raises(PermissionError):
            validate_read_only_sql(bad)
