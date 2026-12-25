"""Valqora 5-folder agent application assembly (`compile_flow` + OTel + guardrails + adapters)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

from valqora import compile_flow, init_otel_telemetry, span

from agent.domain.actions import execute_operator_action
from agent.domain.rules import build_overview_snapshot, evaluate_records
from agent.guardrails import post_llm, pre_llm
from agent.mcp_client import MCPClient
from agent.prompts import build_system_prompt
from infra.config import load_config
from infra.database import get_database
from infra.memory import get_memory
from infra.sync import get_sync_manager

init_otel_telemetry(service_name="agent")

DEFAULT_FLOW_PATH = "agent.flow.json"
FLOW_PATH = (
    DEFAULT_FLOW_PATH
    if os.path.exists(DEFAULT_FLOW_PATH)
    else str(Path(__file__).resolve().parent.parent / "agent.flow.json")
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


def get_state() -> Dict[str, Any]:
    """Return the complete operational workspace snapshot for `GET /api/state`."""
    with span("app.get_state", service="agent", kind="SERVER"):
        records = db.list_records(limit=cfg.data.max_rows)
        trends = db.get_trend_series()
        audit_log = db.get_audit_log(limit=25)
        return build_overview_snapshot(
            records=records,
            trend_series=trends,
            audit_log=audit_log,
            runtime_info=_runtime_summary(),
            agent_info={
                "name": cfg.agent.name,
                "slug": cfg.agent.slug,
                "mode": cfg.agent.mode,
                "model": cfg.agent.model,
            },
        )


def execute_action(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute an audited operator or sync action for `POST /api/action`."""
    with span("app.execute_action", service="agent", kind="SERVER"):
        res = execute_operator_action(payload, db=db, config=cfg, sync_manager=sync_manager)
        res["state"] = get_state()
        return res


def run_sweep(ctx: Any = None) -> Dict[str, Any]:
    """Run a deterministic 0-LLM 3-way PO/GRN/Invoice variance sweep for `POST /api/sweep`."""
    _ = ctx
    with span(
        "app.run_sweep",
        service="agent",
        kind="AGENT",
        attributes={"agent.name": cfg.agent.slug, "valqora.trigger": "schedule"},
    ) as sweep_attrs:
        state = get_state()
        records = state.get("records") or []
        pending_statuses = {"flagged", "open", "revision_requested"}
        active_records = [
            r for r in records if str(r.get("status") or "").lower() not in ("approved", "resolved")
        ]
        actionable = [r for r in active_records if str(r.get("severity") or "").lower() in ("critical", "warning")]
        critical = [r for r in actionable if str(r.get("severity") or "").lower() == "critical"]
        pending_approvals = sum(
            1 for r in records if str(r.get("status") or "").lower() in pending_statuses
        )
        total_billed = round(sum(float(r.get("billed_usd") or 0.0) for r in records), 2)
        flagged_variance = round(sum(max(0.0, float(r.get("variance_usd") or 0.0)) for r in active_records), 2)

        items = [
            {
                "id": str(r.get("id") or f"INV-{idx:03d}"),
                "severity": str(r.get("severity") or "warning").lower(),
                "title": (
                    f"{r.get('id')} · {r.get('vendor') or 'Vendor'} "
                    f"(${float(r.get('variance_usd') or 0.0):,.2f} variance)"
                ),
                "detail": (
                    f"Billed ${float(r.get('billed_usd') or 0.0):,.2f} vs expected "
                    f"${float(r.get('expected_usd') or 0.0):,.2f} · "
                    f"{r.get('rule_detail') or ''} · Route: {r.get('approval_tier') or 'Finance'}."
                ).strip(),
                "action_required": str(r.get("status") or "").lower() in pending_statuses,
            }
            for idx, r in enumerate(actionable[:10], start=1)
        ]
        if actionable:
            headline = (
                f"AP audit: ${flagged_variance:,.2f} flagged variance across {len(actionable)} invoice(s) "
                f"({len(critical)} critical), {pending_approvals} pending sign-off"
            )
            summary = (
                f"Deterministic 3-way PO/GRN/Invoice sweep audited {len(records)} invoice(s) "
                f"(${total_billed:,.2f} billed) with 0 LLM calls. Flagged {len(actionable)} exception(s) "
                f"({len(critical)} critical) totaling ${flagged_variance:,.2f} variance, with "
                f"{pending_approvals} invoice(s) pending approval."
            )
        else:
            headline = f"AP audit: All {len(records)} invoice(s) matched (${total_billed:,.2f} billed)"
            summary = (
                f"Deterministic 3-way PO/GRN/Invoice sweep audited {len(records)} invoice(s) "
                f"(${total_billed:,.2f} billed) with 0 LLM calls. No unapproved variances remain "
                f"({pending_approvals} pending approval(s))."
            )
        sweep_attrs["valqora.sweep.findings_count"] = len(actionable)
        sweep_attrs["valqora.sweep.critical_count"] = len(critical)
        sweep_attrs["valqora.sweep.pending_approvals"] = pending_approvals
        sweep_attrs["output.value"] = summary
        return {
            "status": "ok",
            "headline": headline,
            "summary": summary,
            "findings_count": len(actionable),
            "critical_count": len(critical),
            "pending_approvals": pending_approvals,
            "guardrail_blocks": 0,
            "llm_cost_usd": 0.0,
            "warehouse_bytes_billed": 0,
            "warehouse_cost_usd": 0.0,
            "items": items,
        }


def _deterministic_fallback_summary(prompt: str) -> str:
    """Grounded summary used ONLY when `CompiledFlow` reports `llm_fallback is True`."""
    records = db.list_records(limit=20)
    findings = evaluate_records(records)
    flagged = [f for f in findings if f.get("severity") in ("critical", "warning")]
    lines = [
        f"Inference gateway is currently unavailable; showing deterministic **Domain Data** summary for `{cfg.agent.name}`:",
        f"- **Monitored Records:** {len(records)} | **Flagged Findings:** {len(flagged)}",
    ]
    for f in flagged[:3]:
        lines.append(f"- `{f['record_id']}` ({f['severity']}): {f['detail']}")
    if prompt:
        lines.append(f"- **Original Request:** `{prompt[:120]}`")
    return "\n".join(lines)


_orig_invoke = app.invoke


def invoke(state: Dict[str, Any], config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Invoke the compiled agent workflow with fail-closed pre/post guardrails and `thread_id` support."""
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
        kind="AGENT",
        attributes={
            "agent.name": cfg.agent.slug,
            "agent.mode": cfg.agent.mode,
            "valqora.trigger": str(current_state.get("valqora.trigger") or "ask"),
            "input.value": prompt,
            **({"session.id": thread_id_str} if thread_id_str else {}),
        },
    ) as span_attrs:
        with span("guardrail.pre_llm", service="agent", kind="GUARDRAIL", attributes={"agent.name": cfg.agent.slug}) as g_attrs:
            decision = pre_llm.inspect_user_prompt(prompt, mode=cfg.agent.mode)
            g_attrs["guardrail.outcome"] = "PASS" if decision.allowed else "BLOCK"
            if not decision.allowed:
                g_attrs["guardrail.reason"] = decision.code
        if not decision.allowed:
            span_attrs["guardrail.blocked"] = True
            span_attrs["guardrail.code"] = decision.code
            span_attrs["output.value"] = decision.refusal_message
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
app.run_sweep = run_sweep
app.list_threads = memory.list_threads
app.get_thread_history = memory.get_thread_history
