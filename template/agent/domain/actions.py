"""Audited operator & autonomous action executor honoring `agent.mode`."""

from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from infra.config import RuntimeConfig
from infra.database import DatabaseAdapter
from infra.sync import DeltaSyncManager

MUTATING_ACTIONS = frozenset({"approve", "reject", "resolve", "escalate", "acknowledge", "flag", "update"})
READ_ONLY_ALLOWED_ACTIONS = frozenset({"refresh", "sync"})
ACTION_STATUS_MAP = {
    "approve": "approved",
    "resolve": "resolved",
    "reject": "rejected",
    "escalate": "escalated",
    "acknowledge": "acknowledged",
    "flag": "flagged",
}


class PolicyViolationError(ValueError):
    """Fail-closed policy refusal mapped to HTTP 403 by `valqora.serve`."""

    status_code = 403


def execute_operator_action(
    payload: Dict[str, Any],
    *,
    db: DatabaseAdapter,
    config: RuntimeConfig,
    sync_manager: Optional[DeltaSyncManager] = None,
) -> Dict[str, Any]:
    """Execute or audit-stage an operator action according to `config.agent.mode`."""
    if not isinstance(payload, dict):
        raise ValueError("Action payload must be a JSON object.")

    action = str(payload.get("action") or payload.get("type") or "").strip().lower()
    if not action:
        raise ValueError("Action field 'action' is required.")

    record_id = str(payload.get("record_id") or payload.get("id") or "").strip()
    actor = str(payload.get("actor") or "operator").strip() or "operator"
    note = str(payload.get("note") or payload.get("reason") or "").strip()
    mode = config.agent.mode
    action_id = f"ACT-{uuid.uuid4().hex[:8].upper()}"

    if action == "sync":
        mgr = sync_manager or DeltaSyncManager(db=db)
        async_mode = bool(payload.get("async", False))
        res = mgr.trigger_async() if async_mode else mgr.run_once()
        db.append_audit_log(
            action_id=action_id,
            record_id=record_id or "SYSTEM",
            action="sync",
            actor=actor,
            mode=mode,
            status=str(res.get("status", "SYNCED")).lower(),
            note=note or "Delta sync executed.",
        )
        return {"status": "SUCCESS", "action_id": action_id, **res}

    if action == "refresh":
        return {"status": "SUCCESS", "action_id": action_id, "message": "State refreshed."}

    if mode == "read-only" and action in MUTATING_ACTIONS:
        db.append_audit_log(
            action_id=action_id,
            record_id=record_id or "UNKNOWN",
            action=action,
            actor=actor,
            mode=mode,
            status="blocked",
            note=note or f"Blocked '{action}' because agent.mode is read-only.",
        )
        raise PolicyViolationError(
            f"Action '{action}' is blocked: this agent is configured in read-only mode."
        )

    if action not in ACTION_STATUS_MAP:
        raise ValueError(f"Unsupported action '{action}'.")

    if not record_id:
        raise ValueError("Field 'record_id' is required for record actions.")

    existing = db.get_record(record_id)
    if existing is None:
        raise ValueError(f"Record '{record_id}' was not found.")

    new_status = ACTION_STATUS_MAP[action]
    if mode == "hitl-approval" and action == "approve" and not payload.get("confirmed", True):
        new_status = "pending_approval"

    updated = db.update_record_status(record_id, new_status)
    audit_entry = db.append_audit_log(
        action_id=action_id,
        record_id=record_id,
        action=action,
        actor=actor,
        mode=mode,
        status=new_status,
        note=note or f"Operator executed '{action}' in {mode} mode.",
    )
    return {
        "status": "SUCCESS",
        "action_id": action_id,
        "record_id": record_id,
        "new_status": new_status,
        "mode": mode,
        "record": updated,
        "audit_entry": audit_entry,
    }
