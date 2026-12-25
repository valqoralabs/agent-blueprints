"""Audited operator action executor for Invoice Approval Auditor (`hitl-approval`)."""

from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from infra.config import RuntimeConfig
from infra.database import DatabaseAdapter
from infra.sync import DeltaSyncManager

MUTATING_ACTIONS = frozenset({
    "approve",
    "dispute",
    "reject",
    "resolve",
    "request_revision",
    "flag",
    "save_draft",
})

ACTION_STATUS_MAP = {
    "approve": "approved",
    "dispute": "disputed",
    "reject": "rejected",
    "resolve": "resolved",
    "request_revision": "revision_requested",
    "flag": "flagged",
}


class PolicyViolationError(ValueError):
    status_code = 403


def execute_operator_action(
    payload: Dict[str, Any],
    *,
    db: DatabaseAdapter,
    config: RuntimeConfig,
    sync_manager: Optional[DeltaSyncManager] = None,
) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Action payload must be a JSON object.")

    action = str(payload.get("action") or payload.get("type") or "").strip().lower()
    if not action:
        raise ValueError("Action field 'action' is required.")

    record_id = str(payload.get("record_id") or payload.get("id") or "").strip()
    actor = str(payload.get("actor") or "finance-reviewer").strip() or "finance-reviewer"
    note = str(payload.get("note") or payload.get("reason") or "").strip()
    draft_memo = payload.get("draft_memo")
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
            note=note or "ERP & PO ledger sync executed.",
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

    if not record_id:
        raise ValueError("Field 'record_id' is required for invoice actions.")

    existing = db.get_record(record_id)
    if existing is None:
        raise ValueError(f"Invoice '{record_id}' was not found.")

    if action == "save_draft":
        if not isinstance(draft_memo, str) or not draft_memo.strip():
            raise ValueError("Field 'draft_memo' must be a non-empty string.")
        updated = db.update_draft_memo(record_id, draft_memo.strip())
        audit_entry = db.append_audit_log(
            action_id=action_id,
            record_id=record_id,
            action="save_draft",
            actor=actor,
            mode=mode,
            status=str(existing.get("status", "open")),
            note=note or "Saved vendor variance memo draft.",
        )
        return {
            "status": "SUCCESS",
            "action_id": action_id,
            "record_id": record_id,
            "new_status": str(existing.get("status", "open")),
            "mode": mode,
            "record": updated,
            "audit_entry": audit_entry,
        }

    if action not in ACTION_STATUS_MAP:
        raise ValueError(f"Unsupported action '{action}'.")

    new_status = ACTION_STATUS_MAP[action]
    if isinstance(draft_memo, str) and draft_memo.strip():
        db.update_draft_memo(record_id, draft_memo.strip())

    updated = db.update_record_status(record_id, new_status)
    default_notes = {
        "approve": "Invoice approved for payment run under hitl-approval gate.",
        "dispute": "Invoice placed on hold and routed for formal vendor dispute.",
        "request_revision": "Returned to AP/vendor for corrected PO or line items.",
        "reject": "Invoice rejected from payment run.",
        "resolve": "Invoice audit resolved.",
    }
    audit_entry = db.append_audit_log(
        action_id=action_id,
        record_id=record_id,
        action=action,
        actor=actor,
        mode=mode,
        status=new_status,
        note=note or default_notes.get(action, f"Operator executed '{action}'."),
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
