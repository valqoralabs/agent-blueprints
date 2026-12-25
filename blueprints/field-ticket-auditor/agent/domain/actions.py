"""Audited human-in-the-loop workflow actions (`approve`, `dispute`, `request_revision`, `sync`)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from agent.domain.rules import audit_all_tickets
from infra.config import RuntimeConfig
from infra.database import DatabaseAdapter
from infra.sync import DeltaSyncManager

ACTION_TO_STATUS = {
    "approve": "approved",
    "dispute": "disputed",
    "request_revision": "revision_requested",
}


def execute_operator_action(
    payload: Dict[str, Any],
    *,
    db: DatabaseAdapter,
    config: RuntimeConfig,
    sync_manager: Optional[DeltaSyncManager] = None,
    verified_actor: str = "",
) -> Dict[str, Any]:
    """Validate and apply an audited ticket workflow action honoring `agent.mode`."""
    if not isinstance(payload, dict):
        raise ValueError("Action payload must be a JSON object.")

    action = str(payload.get("action") or "").strip().lower()
    if action == "sync":
        if sync_manager is None:
            raise ValueError("Sync manager is not configured.")
        if payload.get("async"):
            return sync_manager.trigger_async()
        return sync_manager.run_once()

    if action not in ACTION_TO_STATUS:
        raise ValueError(
            f"Unsupported action '{action}'. Expected one of: {sorted(ACTION_TO_STATUS.keys())} or 'sync'."
        )

    if config.agent.mode == "read-only":
        raise PermissionError("Action blocked: agent.mode is set to 'read-only'.")

    ticket_id = str(payload.get("ticket_id") or payload.get("record_id") or "").strip()
    if not ticket_id:
        raise ValueError("Parameter 'ticket_id' is required.")

    raw_note = str(payload.get("note") or "").strip()
    if action in ("dispute", "request_revision") and not raw_note:
        raise ValueError(f"A reviewer note is required when performing '{action}'.")
    note = raw_note or "Approved following field ticket audit review."

    actor = (verified_actor or str(payload.get("actor") or "").strip() or "audit-supervisor").lower()

    # Compute deterministic variance receipt for the immutable audit trail entry.
    tickets = db.list_tickets(limit=500)
    msa_rates = db.list_msa_rates()
    afe_budgets = db.list_afe_budgets()
    audited, _, _ = audit_all_tickets(tickets, msa_rates, afe_budgets)
    target = next((t for t in audited if t["ticket_id"] == ticket_id), None)
    if target is None:
        raise KeyError(f"Ticket '{ticket_id}' not found.")

    new_status = ACTION_TO_STATUS[action]
    entry = db.update_ticket_status(
        ticket_id=ticket_id,
        action=action,
        new_status=new_status,
        actor=actor,
        mode=config.agent.mode,
        variance_usd=float(target["variance_usd"]),
        note=note,
    )
    return {
        "status": "SUCCESS",
        "action": action,
        "ticket_id": ticket_id,
        "previous_status": entry["previous_status"],
        "new_status": new_status,
        "variance_usd": entry["variance_usd"],
        "audit_entry": entry,
        "message": f"Ticket {ticket_id} moved to {new_status.replace('_', ' ')}.",
    }
