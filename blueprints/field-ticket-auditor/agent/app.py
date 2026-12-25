"""Field Ticket Auditor Valqora application assembly (`compile_flow` + OTel + guardrails + routes)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

from valqora import RequestContext, compile_flow, get_verified_user_email, init_otel_telemetry, span

from agent.domain.actions import execute_operator_action
from agent.domain.drafting import draft_ticket_communication
from agent.domain.rules import audit_all_tickets, build_overview_snapshot
from agent.guardrails import post_llm, pre_llm
from agent.mcp_client import MCPClient
from agent.prompts import build_system_prompt
from infra.config import load_config
from infra.database import get_database
from infra.memory import get_memory
from infra.sync import get_sync_manager

init_otel_telemetry(service_name="agent")

DEFAULT_FLOW_PATH = "agent/agent.flow.json"
FLOW_PATH = (
    DEFAULT_FLOW_PATH
    if os.path.exists(DEFAULT_FLOW_PATH)
    else str(Path(__file__).resolve().parent / "agent.flow.json")
)

cfg = load_config()
db = get_database(cfg)
memory = get_memory(cfg)
sync_manager = get_sync_manager(db=db)
mcp_client = MCPClient(config=cfg, db=db, memory=memory)
_tools = mcp_client.build_tools()

app = compile_flow(
    FLOW_PATH,
    handlers={
        "tools_node": _tools,
        "database": _tools["query_domain_sql"],
        "memory_node": memory.recall,
        "guardrail": post_llm.sanitize_output,
    },
)
app.flow_data["system_prompt"] = build_system_prompt(cfg)
app.checkpointer = memory.checkpointer


def _runtime_summary() -> Dict[str, Any]:
    return {
        "mode": cfg.agent.mode,
        "data": db.status_summary(),
        "memory": memory.status_summary(),
        "mcp": {
            "expose_server": cfg.mcp.expose_server,
            "transport": cfg.mcp.transport,
            "inbuilt_tools": [t["name"] for t in mcp_client.list_tools()],
            "external_servers": mcp_client.external_servers_status(),
        },
        "sync": db.get_sync_state(),
    }


def get_state(ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    """Return the complete Field Ticket Auditor snapshot for `GET /api/state`."""
    _ = ctx
    with span("app.get_state", service="agent", kind="SERVER"):
        tickets = db.list_tickets(limit=cfg.data.max_rows)
        msa_rates = db.list_msa_rates()
        afe_budgets = db.list_afe_budgets()
        audit_log = db.get_audit_trail(limit=100)
        drafts = db.list_drafts(limit=30)
        return build_overview_snapshot(
            tickets=tickets,
            msa_rates=msa_rates,
            afe_budgets=afe_budgets,
            audit_log=audit_log,
            drafts=drafts,
            runtime_info=_runtime_summary(),
            agent_info={
                "name": cfg.agent.name,
                "slug": cfg.agent.slug,
                "mode": cfg.agent.mode,
                "model": cfg.agent.model,
            },
        )


def execute_action(payload: Dict[str, Any], ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    """Execute an audited HITL workflow action (`approve`, `dispute`, `request_revision`, `sync`)."""
    verified_actor = get_verified_user_email(ctx) if ctx is not None else ""
    with span("app.execute_action", service="agent", kind="SERVER"):
        try:
            res = execute_operator_action(
                payload,
                db=db,
                config=cfg,
                sync_manager=sync_manager,
                verified_actor=verified_actor,
            )
        except KeyError as exc:
            err = ValueError(str(exc))
            setattr(err, "status_code", 404)
            raise err from exc
        except PermissionError as exc:
            err = ValueError(str(exc))
            setattr(err, "status_code", 403)
            raise err from exc
        res["state"] = get_state()
        return res


@app.route("/api/tickets", methods=("GET",))
def handle_list_tickets(ctx: RequestContext):
    tickets = db.list_tickets(limit=cfg.data.max_rows)
    audited, _, _ = audit_all_tickets(tickets, db.list_msa_rates(), db.list_afe_budgets())
    status_filter = (ctx.query.get("status") or "").strip().lower()
    vendor_filter = (ctx.query.get("vendor") or "").strip().upper()
    afe_filter = (ctx.query.get("afe") or "").strip().upper()
    if status_filter:
        audited = [t for t in audited if str(t["workflow_status"]).lower() == status_filter]
    if vendor_filter:
        audited = [t for t in audited if str(t["vendor_id"]).upper() == vendor_filter]
    if afe_filter:
        audited = [t for t in audited if str(t["afe_id"]).upper() == afe_filter]
    return {"status": "OK", "count": len(audited), "tickets": audited}


@app.route("/api/reference", methods=("GET",))
def handle_reference(ctx: RequestContext):
    _ = ctx
    tickets = db.list_tickets(limit=cfg.data.max_rows)
    msa_rates = db.list_msa_rates()
    afe_budgets = db.list_afe_budgets()
    _, _, afe_util = audit_all_tickets(tickets, msa_rates, afe_budgets)
    return {"status": "OK", "msa_rates": msa_rates, "afe_budgets": afe_util}


@app.route("/api/draft", methods=("POST",))
def handle_draft(ctx: RequestContext):
    payload = ctx.json(default={})
    if not isinstance(payload, dict):
        return (400, {"error": "JSON object body required"})
    ticket_id = str(payload.get("ticket_id") or "").strip()
    kind = str(payload.get("kind") or "dispute").strip().lower()
    if not ticket_id:
        return (400, {"error": "ticket_id is required"})
    if kind not in ("dispute", "summary"):
        return (400, {"error": "kind must be 'dispute' or 'summary'"})

    tickets = db.list_tickets(limit=cfg.data.max_rows)
    audited, _, _ = audit_all_tickets(tickets, db.list_msa_rates(), db.list_afe_budgets())
    target = next((t for t in audited if t["ticket_id"] == ticket_id), None)
    if target is None:
        return (404, {"error": f"Ticket '{ticket_id}' not found"})

    draft = draft_ticket_communication(target, kind=kind, model=cfg.agent.model)
    actor = get_verified_user_email(ctx) or "audit-supervisor"
    saved = db.save_draft(
        ticket_id=draft["ticket_id"],
        kind=draft["kind"],
        provenance=draft["provenance"],
        subject=draft["subject"],
        body=draft["body"],
        created_by=actor,
    )
    return (200, {"status": "SUCCESS", "draft": saved})


def _deterministic_fallback_summary(prompt: str) -> str:
    """Grounded summary used ONLY when `CompiledFlow` reports `llm_fallback is True`."""
    tickets = db.list_tickets(limit=cfg.data.max_rows)
    audited, findings, afe_util = audit_all_tickets(tickets, db.list_msa_rates(), db.list_afe_budgets())
    total_billed = sum(float(t["billed_usd"]) for t in audited)
    flagged_var = sum(float(t["variance_usd"]) for t in audited if float(t["variance_usd"]) > 0)
    flagged_tickets = [t for t in audited if not t["clean_pass"]]
    clean_tickets = [t for t in audited if t["clean_pass"]]
    breaches = [a for a in afe_util if a["status"] == "breach"]

    lines = [
        f"Showing deterministic **Field Ticket Audit** summary for `{cfg.agent.name}`:",
        f"- **Total Billed:** `${total_billed:,.2f}` across **{len(audited)}** tickets | **Clean Pass:** `{len(clean_tickets)}/{len(audited)}`",
        f"- **Flagged Variance:** `${flagged_var:,.2f}` across **{len(flagged_tickets)}** flagged tickets | **AFE Breaches:** `{len(breaches)}`",
    ]
    for t in flagged_tickets[:4]:
        codes = ", ".join(t["anomaly_codes"])
        lines.append(
            f"- `{t['ticket_id']}` ({t['vendor_name']}, **{t['well_name']}**): "
            f"Billed `${float(t['billed_usd']):,.2f}` · Variance **`+${float(t['variance_usd']):,.2f}`** ({codes})"
        )
    if prompt:
        lines.append(f"- *Query:* `{prompt[:120]}`")
    if findings:
        lines.append("- Use **Draft Dispute** in the Ticket Inspector to generate a clause-cited vendor letter.")
    return "\n".join(lines)


_orig_invoke = app.invoke


def invoke(state: Dict[str, Any], config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Invoke the compiled workflow with fail-closed pre/post guardrails and `thread_id` checkpointing."""
    current_state = dict(state) if isinstance(state, dict) else {"user_prompt": str(state)}
    prompt = str(current_state.get("user_prompt") or "").strip()

    thread_id = None
    if isinstance(config, dict):
        configurable = config.get("configurable")
        if isinstance(configurable, dict):
            thread_id = configurable.get("thread_id")
    if not thread_id:
        thread_id = current_state.get("thread_id")
    thread_id_str = str(thread_id).strip() if thread_id else ""

    with span(
        "app.ask",
        service="agent",
        kind="SERVER",
        attributes={"agent.name": cfg.agent.slug, "agent.mode": cfg.agent.mode},
    ) as span_attrs:
        decision = pre_llm.inspect_user_prompt(prompt, mode=cfg.agent.mode)
        if not decision.allowed:
            span_attrs["guardrail.blocked"] = True
            span_attrs["guardrail.code"] = decision.code
            blocked_res: Dict[str, Any] = {
                "status": "BLOCKED",
                "agent_name": cfg.agent.slug,
                "mode": cfg.agent.mode,
                "model_engine": cfg.agent.model,
                "guardrail_verified": True,
                "guardrail_blocked": True,
                "guardrail_reason": decision.code,
                "llm_fallback": False,
                "tool_calls": [],
                "response": decision.refusal_message,
                "final_output": decision.refusal_message,
            }
            if thread_id_str:
                prior = memory.recall(thread_id_str, {"thread_id": thread_id_str})
                msgs = list(prior.get("messages") or [])
                if prompt:
                    msgs.append({"role": "user", "content": prompt})
                msgs.append({"role": "assistant", "content": decision.refusal_message})
                ckpt = memory.save(
                    thread_id=thread_id_str,
                    state=blocked_res,
                    messages=msgs,
                    metadata={"agent_name": cfg.agent.slug, "blocked": True},
                )
                blocked_res["thread_id"] = thread_id_str
                blocked_res["checkpoint_id"] = ckpt["checkpoint_id"]
                blocked_res["messages"] = msgs
            post_llm.sanitize_output(blocked_res)
            return blocked_res

        eff_config = dict(config) if isinstance(config, dict) else {}
        if thread_id_str:
            configurable = dict(eff_config.get("configurable") or {})
            configurable.setdefault("thread_id", thread_id_str)
            eff_config["configurable"] = configurable
            current_state["thread_id"] = thread_id_str

        result = _orig_invoke(current_state, config=eff_config if eff_config else None)

        if result.get("llm_fallback") is True:
            fallback_text = _deterministic_fallback_summary(prompt)
            result["response"] = fallback_text
            result["final_output"] = fallback_text

        sanitized = post_llm.sanitize_output(result)
        result["guardrail_verified"] = True
        result["guardrail_blocked"] = False
        result["sanitized"] = sanitized
        return result


app.invoke = invoke
app.get_state = get_state
app.execute_action = execute_action
app.list_threads = memory.list_threads
app.get_thread_history = memory.get_thread_history
