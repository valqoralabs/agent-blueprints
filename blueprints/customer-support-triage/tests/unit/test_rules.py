"""Unit tests for deterministic customer support triage rules, urgency scoring, and approval actions."""

from pathlib import Path
import tempfile

import pytest

from agent.domain.actions import PolicyViolationError, execute_operator_action
from agent.domain.rules import (
    compute_kpis,
    compute_urgency_score,
    evaluate_record,
    evaluate_record_findings,
    evaluate_records,
)
from infra.config import AgentConfig, DataConfig, RuntimeConfig
from infra.database import DatabaseAdapter


def test_deterministic_support_rules_and_urgency_scoring() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-sup-rules-"))
    cfg = RuntimeConfig(data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")))
    db = DatabaseAdapter(cfg)
    records = db.list_records()
    assert len(records) == 10

    findings = evaluate_records(records)
    by_id = {f["record_id"]: f for f in findings}
    assert by_id["SUP-2041"]["severity"] == "critical"
    assert by_id["SUP-2043"]["rule_id"] == "RULE-SECURITY-ESC" or any(
        f.rule_id == "RULE-SECURITY-ESC" for f in evaluate_record_findings(db.get_record("SUP-2043"))
    )
    assert any(f.rule_id == "RULE-REFUND-CAP" for f in evaluate_record_findings(db.get_record("SUP-2041")))
    assert any(f.rule_id == "RULE-REPEAT-CONTACT" for f in evaluate_record_findings(db.get_record("SUP-2044")))
    assert evaluate_record(db.get_record("SUP-2046")).severity == "ok"

    assert compute_urgency_score(db.get_record("SUP-2041")) > compute_urgency_score(db.get_record("SUP-2046"))

    kpis = compute_kpis(records, findings)
    assert len(kpis) == 4
    kpi_map = {k["id"]: k for k in kpis}
    assert int(kpi_map["sla_breaches"]["value"]) >= 4


def test_read_only_mode_blocks_mutations_and_records_audit() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-sup-ro-"))
    cfg = RuntimeConfig(
        agent=AgentConfig(mode="read-only", name="Support Triage", slug="customer-support-triage"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")),
    )
    db = DatabaseAdapter(cfg)
    with pytest.raises(PolicyViolationError):
        execute_operator_action({"action": "approve", "record_id": "SUP-2041"}, db=db, config=cfg)

    log = db.get_audit_log()
    assert any(entry["status"] == "blocked" and entry["record_id"] == "SUP-2041" for entry in log)


def test_approval_gate_actions_and_persistence_across_reload() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="vq-sup-hitl-"))
    db_path = str(tmp / "state.db")
    cfg = RuntimeConfig(
        agent=AgentConfig(mode="hitl-approval", name="Support Triage", slug="customer-support-triage"),
        data=DataConfig(provider="inbuilt", sqlite_path=db_path),
    )
    db = DatabaseAdapter(cfg)

    saved = execute_operator_action(
        {"action": "save_draft", "record_id": "SUP-2045", "draft_reply": "Updated credit confirmation reply."},
        db=db,
        config=cfg,
    )
    assert saved["status"] == "SUCCESS"
    assert saved["record"]["draft_reply"] == "Updated credit confirmation reply."

    approved = execute_operator_action(
        {"action": "approve", "record_id": "SUP-2045", "note": "Verified $45 sandbox credit."},
        db=db,
        config=cfg,
    )
    assert approved["new_status"] == "approved"

    revised = execute_operator_action(
        {"action": "request_revision", "record_id": "SUP-2042", "note": "Confirm SAML cert fingerprint."},
        db=db,
        config=cfg,
    )
    assert revised["new_status"] == "revision_requested"

    escalated = execute_operator_action(
        {"action": "escalate", "record_id": "SUP-2043", "note": "Paged Security Lead."},
        db=db,
        config=cfg,
    )
    assert escalated["new_status"] == "escalated"

    # Simulate process restart / fresh SQLite adapter
    reloaded = DatabaseAdapter(cfg)
    assert reloaded.get_record("SUP-2045")["status"] == "approved"
    assert reloaded.get_record("SUP-2045")["draft_reply"] == "Updated credit confirmation reply."
    assert reloaded.get_record("SUP-2042")["status"] == "revision_requested"
    assert reloaded.get_record("SUP-2043")["status"] == "escalated"
    assert len(reloaded.get_audit_log()) >= 4
