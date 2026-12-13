"""Unit tests for deterministic 0-LLM domain rules and audited actions."""

from pathlib import Path

import pytest

from agent.domain.actions import PolicyViolationError, execute_operator_action
from agent.domain.rules import build_overview_snapshot, compute_kpis, evaluate_records
from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig
from infra.database import DatabaseAdapter


def _make_config(tmp_path: Path, mode: str = "hitl-approval") -> RuntimeConfig:
    return RuntimeConfig(
        agent=AgentConfig(name="Test Agent", slug="test-agent", mode=mode),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )


def test_deterministic_rule_evaluation_and_kpis(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path)
    db = DatabaseAdapter(cfg)
    records = db.list_records()
    findings = evaluate_records(records)
    kpis = compute_kpis(records, findings)

    by_id = {f["record_id"]: f for f in findings}
    assert by_id["INV-2026-8802"]["severity"] == "critical"
    assert by_id["INV-2026-8802"]["provenance"] == "Domain Data"
    assert by_id["INV-2026-8803"]["severity"] == "warning"
    assert by_id["INV-2026-8801"]["severity"] == "ok"

    kpi_map = {k["id"]: k for k in kpis}
    assert kpi_map["total_records"]["value"] == "4"
    assert kpi_map["flagged_exceptions"]["value"] == "2"

    snapshot = build_overview_snapshot(
        records=records,
        trend_series=db.get_trend_series(),
        audit_log=db.get_audit_log(),
        runtime_info={"mode": cfg.agent.mode},
        agent_info={"name": cfg.agent.name, "slug": cfg.agent.slug, "mode": cfg.agent.mode},
    )
    assert snapshot["status"] == "OK"
    assert len(snapshot["rule_breakdown"]) >= 2


def test_read_only_mode_blocks_mutations_and_records_audit(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, mode="read-only")
    db = DatabaseAdapter(cfg)

    with pytest.raises(PolicyViolationError) as exc_info:
        execute_operator_action({"action": "approve", "record_id": "INV-2026-8802"}, db=db, config=cfg)

    assert exc_info.value.status_code == 403
    audit = db.get_audit_log()
    assert audit[0]["status"] == "blocked"
    assert db.get_record("INV-2026-8802")["status"] == "flagged"


def test_hitl_approval_updates_status_and_writes_audit(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, mode="hitl-approval")
    db = DatabaseAdapter(cfg)

    res = execute_operator_action(
        {"action": "approve", "record_id": "INV-2026-8802", "actor": "analyst@example.com", "note": "Verified batch"},
        db=db,
        config=cfg,
    )
    assert res["status"] == "SUCCESS"
    assert res["new_status"] == "approved"
    assert db.get_record("INV-2026-8802")["status"] == "approved"
    assert db.get_audit_log()[0]["actor"] == "analyst@example.com"
