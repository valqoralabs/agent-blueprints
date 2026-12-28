"""Valqora 5-folder agent application assembly (`compile_flow` + OTel + guardrails + adapters)."""

from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from valqora import RequestContext, compile_flow, init_otel_telemetry, span

from agent.domain.actions import execute_operator_action
from agent.domain.rules import build_overview_snapshot, evaluate_records
from agent.guardrails import post_llm, pre_llm
from agent.mcp_client import MCPClient, get_tool_trace, reset_tool_trace, start_tool_trace
from agent.prompts import build_system_prompt
from infra.config import load_config
from infra.connectors.cloud_drives import get_cloud_drive_manager
from infra.database import get_database
from infra.memory import get_memory
from infra.packs import get_active_pack, get_app_title, seed_pack_documents_and_glossary
from infra.sources import get_sources
from infra.sync import get_sync_manager
from infra.user_threads import AccessDeniedError, ThreadNotFoundError, get_user_threads

init_otel_telemetry(service_name="agent")

DEFAULT_FLOW_PATH = "agent/agent.flow.json"
FLOW_PATH = (
    DEFAULT_FLOW_PATH
    if os.path.exists(DEFAULT_FLOW_PATH)
    else str(Path(__file__).resolve().parent / "agent.flow.json")
)

cfg = load_config()
active_pack = get_active_pack()
app_title = get_app_title()
db = get_database(cfg)
sources = get_sources(cfg, db=db)
try:
    seed_pack_documents_and_glossary(sources, active_pack)
except Exception:
    pass
cloud_drives = get_cloud_drive_manager()
if os.getenv("INSIGHTS_AUTO_SYNC_CLOUD") == "1":
    try:
        cloud_drives.sync(sources)
    except Exception:
        pass
memory = get_memory(cfg)
user_threads = get_user_threads(cfg)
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
    src = sources.list_sources()
    return {
        "mode": cfg.agent.mode,
        "data": db.status_summary(),
        "memory": memory.status_summary(),
        "sources": {
            "tables_count": len(src.get("tables") or []),
            "documents_count": len(src.get("documents") or []),
            "dictionary_count": int(src.get("dictionary_count") or 0),
            "fts_enabled": bool(src.get("fts_enabled", False)),
        },
        "mcp": {
            "expose_server": cfg.mcp.expose_server,
            "transport": cfg.mcp.transport,
            "inbuilt_tools": [t["name"] for t in mcp_client.list_tools()],
            "external_servers": mcp_client.external_servers_status(),
        },
        "sync": db.get_sync_state(),
    }


def _infer_chart_from_rows(
    title: str,
    columns: List[str],
    rows: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not rows or len(rows) < 2 or len(rows) > 30 or len(columns) < 2:
        return None
    label_col: Optional[str] = None
    numeric_cols: List[str] = []
    for col in columns:
        vals = [r.get(col) for r in rows if r.get(col) is not None]
        if not vals:
            continue
        is_num = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)
        if is_num:
            numeric_cols.append(col)
        elif label_col is None:
            label_col = col
    if not label_col or not numeric_cols:
        return None
    y_keys = numeric_cols[:2]
    if len(y_keys) == 2:
        max0 = max((abs(float(r.get(y_keys[0]) or 0)) for r in rows[:30]), default=0.0)
        max1 = max((abs(float(r.get(y_keys[1]) or 0)) for r in rows[:30]), default=0.0)
        if max0 > 0 and max1 > 0 and max(max0 / max1, max1 / max0) > 20.0:
            pref_tokens = ("amount", "total", "value", "revenue", "cost", "ngn", "usd", "pct", "rate", "dos", "score")
            c0_low, c1_low = y_keys[0].lower(), y_keys[1].lower()
            c0_pref = any(t in c0_low for t in pref_tokens)
            c1_pref = any(t in c1_low for t in pref_tokens)
            if c1_pref and not c0_pref:
                chosen = y_keys[1]
            elif c0_pref and not c1_pref:
                chosen = y_keys[0]
            elif "count" in c0_low or "cnt" in c0_low:
                chosen = y_keys[1]
            else:
                chosen = y_keys[0]
            y_keys = [chosen]
    looks_temporal = any(k in label_col.lower() for k in ("date", "period", "month", "week", "year", "day", "time"))
    chart_type = "line" if looks_temporal else "bar"
    chart_data = []
    for r in rows[:30]:
        entry: Dict[str, Any] = {label_col: str(r.get(label_col) or "")}
        for yk in y_keys:
            entry[yk] = float(r.get(yk) or 0)
        chart_data.append(entry)
    return {
        "type": chart_type,
        "title": title,
        "x_key": label_col,
        "y_keys": y_keys,
        "data": chart_data,
    }


def extract_answer_artifacts(result: Dict[str, Any]) -> Dict[str, Any]:
    """Derive verifiable UI artifacts (tables, charts, citations, SQL) strictly from real tool outputs."""
    raw_results = result.get("tool_results")
    items: List[Any]
    if isinstance(raw_results, list):
        items = raw_results
    elif isinstance(raw_results, dict):
        items = [raw_results]
    else:
        items = []

    tables: List[Dict[str, Any]] = []
    charts: List[Dict[str, Any]] = []
    citations: List[Dict[str, Any]] = []
    sql_queries: List[str] = []
    seen_cite_keys = set()

    for item in items:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("citations"), list):
            for c in item["citations"]:
                if not isinstance(c, dict):
                    continue
                cid = str(c.get("chunk_id") or c.get("doc_id") or c.get("excerpt") or "")
                if cid in seen_cite_keys:
                    continue
                seen_cite_keys.add(cid)
                citations.append(
                    {
                        "citation_key": f"[{len(citations) + 1}]",
                        "doc_id": str(c.get("doc_id") or ""),
                        "filename": str(c.get("filename") or "document"),
                        "section": str(c.get("section") or "Excerpt"),
                        "excerpt": str(c.get("excerpt") or ""),
                    }
                )
        data_rows = item.get("data")
        if isinstance(data_rows, list) and data_rows and isinstance(data_rows[0], dict):
            cols = [str(k) for k in data_rows[0].keys()]
            sql_text = str(item.get("query") or item.get("sql") or "").strip()
            if sql_text and sql_text not in sql_queries:
                sql_queries.append(sql_text)
            title = "Query Results" if sql_text else "Data Results"
            normalized_rows = [{c: r.get(c) for c in cols} for r in data_rows[:100]]
            tables.append(
                {
                    "title": title,
                    "sql": sql_text,
                    "columns": cols,
                    "rows": normalized_rows,
                }
            )
            chart = _infer_chart_from_rows(title, cols, normalized_rows)
            if chart is not None:
                charts.append(chart)

    return {
        "tables": tables,
        "charts": charts,
        "citations": citations,
        "sql_queries": sql_queries,
    }


@app.route("/api/sources", methods=("GET",))
def api_list_sources(ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    _ = ctx
    return {
        "status": "OK",
        **sources.list_sources(),
        "dictionary": sources.get_data_dictionary(),
    }


try:
    _upload_route = app.route("/api/sources/upload", methods=("POST",), max_body_bytes=15 * 1024 * 1024)
except TypeError:
    _upload_route = app.route("/api/sources/upload", methods=("POST",))


def _get_header_ci(ctx: Optional[RequestContext], name: str) -> str:
    if ctx is None:
        return ""
    hdrs = getattr(ctx, "headers", None) or {}
    if not hasattr(hdrs, "items"):
        return ""
    target = name.lower()
    for k, v in hdrs.items():
        if str(k).lower() == target:
            return str(v or "").strip()
    return ""


def _resolve_user(ctx: Optional[RequestContext]) -> Dict[str, Any]:
    raw_email = (getattr(ctx, "user_email", "") if ctx is not None else "") or _get_header_ci(ctx, "X-Valqora-User-Email")
    email = raw_email.strip().lower()
    perm = _get_header_ci(ctx, "X-Valqora-App-Permission").lower()
    if email:
        handle = email.split("@", 1)[0] or email
        return {
            "email": email,
            "display_name": handle,
            "initial": handle[:1].upper() or "U",
            "permission": perm or "owner",
            "authenticated": True,
        }
    return {
        "email": "local@workspace",
        "display_name": "local",
        "initial": "L",
        "permission": perm or "owner",
        "authenticated": False,
    }


def _require_editor(ctx: Optional[RequestContext]) -> Dict[str, Any]:
    user = _resolve_user(ctx)
    if user["permission"] == "viewer":
        raise AccessDeniedError("Viewer role has read-only access to workspace data settings.")
    return user


def _err_tuple(exc: Exception) -> tuple:
    code = int(getattr(exc, "status_code", 403 if isinstance(exc, AccessDeniedError) else 404))
    return (code, {"error": str(exc)})


@_upload_route
def api_upload_source(ctx: RequestContext) -> Any:
    try:
        _require_editor(ctx)
    except AccessDeniedError as exc:
        return _err_tuple(exc)
    payload = ctx.json(default={}) or {}
    filename = str(payload.get("filename") or "").strip()
    if not filename:
        raise ValueError("Field 'filename' is required.")
    raw_b64 = str(payload.get("content_base64") or "").strip()
    raw_text = payload.get("content")
    if raw_b64:
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except Exception as exc:
            raise ValueError("Invalid 'content_base64' payload.") from exc
    elif isinstance(raw_text, str):
        raw_bytes = raw_text.encode("utf-8")
    else:
        raise ValueError("Provide either 'content_base64' or UTF-8 'content'.")

    category = str(payload.get("category") or "general").strip()
    description = str(payload.get("description") or "").strip()
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        ingested = sources.ingest_csv(filename, raw_bytes, description=description)
    elif ext == ".xlsx":
        ingested = sources.ingest_xlsx(filename, raw_bytes, description=description)
    elif ext == ".parquet":
        ingested = sources.ingest_parquet(filename, raw_bytes, description=description)
    else:
        ingested = sources.ingest_document(filename, raw_bytes, category=category)

    return {
        "status": "ok",
        "ingested": ingested,
        "sources": sources.list_sources(),
        "dictionary": sources.get_data_dictionary(),
    }


def _connectors_payload() -> Dict[str, Any]:
    db_status = dict(db.status_summary())
    if db.has_external_connector():
        counts = sources.cached_external_table_counts()
        db_status["available_tables_count"] = counts["available_tables_count"]
        db_status["selected_tables_count"] = counts["selected_tables_count"]
    return {
        "status": "ok",
        "database": db_status,
        "cloud_drives": cloud_drives.status(),
        "upload_formats": ["csv", "xlsx", "parquet", "pdf", "docx", "md", "txt", "png", "jpg", "tiff"],
    }


@app.route("/api/connectors", methods=("GET",))
def api_list_connectors(ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    _ = ctx
    return _connectors_payload()


@app.route("/api/connectors/sync", methods=("POST",))
def api_sync_connectors(ctx: RequestContext) -> Any:
    try:
        _require_editor(ctx)
    except AccessDeniedError as exc:
        return _err_tuple(exc)
    payload = ctx.json(default={}) or {}
    provider = str(payload.get("provider") or "").strip().lower()
    force = bool(payload.get("force", False))
    synced = cloud_drives.sync(sources, provider=provider, force=force)
    return {
        "status": "ok",
        "synced": synced,
        "connectors": _connectors_payload(),
        "sources": sources.list_sources(),
        "dictionary": sources.get_data_dictionary(),
    }


@app.route("/api/connectors/database/tables", methods=("GET",))
def api_browse_database_tables(ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    _ = ctx
    return {
        "status": "ok",
        "database": db.status_summary(),
        "tables": sources.browse_external_tables(),
        "selected_tables": sources.get_selected_external_tables(),
    }


@app.route("/api/connectors/database/tables/selection", methods=("PUT",))
def api_save_database_tables(ctx: RequestContext) -> Any:
    try:
        _require_editor(ctx)
    except AccessDeniedError as exc:
        return _err_tuple(exc)
    payload = ctx.json(default={}) or {}
    raw_tables = payload.get("tables")
    if raw_tables is None:
        selected = sources.set_selected_external_tables(None)
    elif isinstance(raw_tables, list):
        selected = sources.set_selected_external_tables([str(t) for t in raw_tables])
    else:
        raise ValueError("Field 'tables' must be a list of table names or null.")
    src_summary = sources.list_sources()
    return {
        "status": "ok",
        "selected_tables": selected,
        "connectors": _connectors_payload(),
        "sources": src_summary,
        "dictionary": sources.get_data_dictionary(),
    }


@app.route("/api/connectors/cloud/browse", methods=("POST",))
def api_browse_cloud_drive(ctx: RequestContext) -> Dict[str, Any]:
    payload = ctx.json(default={}) or {}
    provider = str(payload.get("provider") or "").strip().lower()
    items = cloud_drives.browse(provider)
    return {
        "status": "ok",
        "provider": provider,
        "items": items,
        "connectors": _connectors_payload(),
    }


@app.route("/api/connectors/cloud/preview", methods=("POST",))
def api_preview_cloud_item(ctx: RequestContext) -> Dict[str, Any]:
    payload = ctx.json(default={}) or {}
    provider = str(payload.get("provider") or "").strip().lower()
    item_id = str(payload.get("item_id") or "").strip()
    kind = str(payload.get("kind") or "document").strip()
    name = str(payload.get("name") or "").strip()
    if not item_id:
        raise ValueError("Field 'item_id' is required.")
    preview = cloud_drives.preview_item(sources, provider, item_id, kind=kind, name=name)
    return {"status": "ok", "preview": preview}


@app.route("/api/connectors/cloud/import", methods=("POST",))
def api_import_cloud_items(ctx: RequestContext) -> Any:
    try:
        _require_editor(ctx)
    except AccessDeniedError as exc:
        return _err_tuple(exc)
    payload = ctx.json(default={}) or {}
    provider = str(payload.get("provider") or "").strip().lower()
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("Field 'items' must be a non-empty list.")
    imported = cloud_drives.import_items(sources, provider, items)
    return {
        "status": "ok",
        "imported": imported,
        "connectors": _connectors_payload(),
        "sources": sources.list_sources(),
        "dictionary": sources.get_data_dictionary(),
    }


@app.route("/api/dictionary", methods=("PUT",))
def api_update_dictionary(ctx: RequestContext) -> Any:
    try:
        _require_editor(ctx)
    except AccessDeniedError as exc:
        return _err_tuple(exc)
    payload = ctx.json(default={}) or {}
    entry = sources.update_dictionary_entry(
        table_name=str(payload.get("table_name") or ""),
        column_name=str(payload.get("column_name") or ""),
        description=str(payload.get("description") or ""),
        aliases=str(payload.get("aliases") or ""),
    )
    return {"status": "ok", "entry": entry}


@app.route("/api/user/me", methods=("GET",))
def api_user_me(ctx: Optional[RequestContext] = None) -> Dict[str, Any]:
    return {"status": "ok", "user": _resolve_user(ctx)}


@app.route("/api/user/threads", methods=("GET",))
def api_user_list_threads(ctx: Optional[RequestContext] = None) -> Any:
    user = _resolve_user(ctx)
    try:
        threads = user_threads.list_threads(user["email"])
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)
    return {
        "status": "ok",
        "user": user,
        "threads": threads,
    }


@app.route("/api/user/threads/detail", methods=("GET",))
def api_user_thread_detail(ctx: RequestContext) -> Any:
    user = _resolve_user(ctx)
    raw_q = (getattr(ctx, "query", None) or {}).get("thread_id")
    if isinstance(raw_q, list):
        raw_q = raw_q[0] if raw_q else ""
    thread_id = str(raw_q or "").strip()
    try:
        detail = user_threads.get_thread(user["email"], thread_id)
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)
    return {"status": "ok", **detail}


@app.route("/api/user/threads/ask", methods=("POST",))
def api_user_thread_ask(ctx: RequestContext) -> Any:
    user = _resolve_user(ctx)
    payload = ctx.json(default={}) or {}
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("Field 'prompt' is required.")
    raw_tid = str(payload.get("thread_id") or "").strip()
    thread_id = raw_tid or f"thr-{uuid.uuid4().hex[:12]}"
    # Fail closed with HTTP 403 if another user owns this thread_id.
    try:
        user_threads.ensure_thread_ownership(user["email"], thread_id)
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)

    scoped_tid = f"{user['email']}::{thread_id}"
    result = invoke(
        {"user_prompt": prompt, "thread_id": scoped_tid},
        config={"configurable": {"thread_id": scoped_tid}},
    )
    response_text = str(result.get("response") or result.get("final_output") or "")
    artifacts = result.get("artifacts") if isinstance(result.get("artifacts"), dict) else {}
    tool_trace = result.get("tool_trace") if isinstance(result.get("tool_trace"), list) else []
    try:
        thread_summary = user_threads.record_turn(
            user["email"],
            thread_id,
            prompt,
            response_text,
            artifacts=artifacts,
            tool_trace=tool_trace,
        )
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)
    return {
        **result,
        "thread_id": thread_id,
        "thread": thread_summary,
        "threads": user_threads.list_threads(user["email"]),
    }


@app.route("/api/user/threads/rename", methods=("PUT",))
def api_user_thread_rename(ctx: RequestContext) -> Any:
    user = _resolve_user(ctx)
    payload = ctx.json(default={}) or {}
    thread_id = str(payload.get("thread_id") or "").strip()
    title = str(payload.get("title") or "").strip()
    try:
        updated = user_threads.rename_thread(user["email"], thread_id, title)
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)
    return {
        "status": "ok",
        "thread": updated,
        "threads": user_threads.list_threads(user["email"]),
    }


@app.route("/api/user/threads/delete", methods=("POST",))
def api_user_thread_delete(ctx: RequestContext) -> Any:
    user = _resolve_user(ctx)
    payload = ctx.json(default={}) or {}
    thread_id = str(payload.get("thread_id") or "").strip()
    try:
        user_threads.delete_thread(user["email"], thread_id)
    except (AccessDeniedError, ThreadNotFoundError) as exc:
        return _err_tuple(exc)
    return {
        "status": "ok",
        "threads": user_threads.list_threads(user["email"]),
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
                "name": app_title,
                "title": app_title,
                "domain_pack": active_pack.id,
                "suggested_prompts": list(active_pack.suggested_prompts),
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
    """Run a deterministic 0-LLM operational sweep for `POST /api/sweep`."""
    _ = ctx
    with span(
        "app.run_sweep",
        service="agent",
        kind="AGENT",
        attributes={"agent.name": cfg.agent.slug, "valqora.trigger": "schedule"},
    ) as sweep_attrs:
        state = get_state()
        records = state.get("records") or []
        findings = state.get("findings") or []
        actionable = [f for f in findings if f.get("severity") in ("critical", "warning")]
        critical = [f for f in actionable if f.get("severity") == "critical"]
        pending_statuses = {"open", "flagged", "revision_requested", "pending"}
        pending_approvals = sum(
            1 for r in records if str(r.get("status") or "").lower() in pending_statuses
        )
        record_status = {str(r.get("id") or ""): str(r.get("status") or "").lower() for r in records}
        sev_rank = {"critical": 2, "warning": 1}
        ordered = sorted(
            actionable,
            key=lambda f: (-sev_rank.get(str(f.get("severity")), 0), str(f.get("record_id") or "")),
        )
        items = [
            {
                "id": str(f.get("record_id") or f.get("rule_id") or f"ITEM-{idx:03d}"),
                "severity": str(f.get("severity") or "warning").lower(),
                "title": str(f.get("title") or f.get("rule_id") or "Flagged record"),
                "detail": str(f.get("detail") or ""),
                "action_required": record_status.get(str(f.get("record_id") or ""), "open") in pending_statuses,
            }
            for idx, f in enumerate(ordered[:10], start=1)
        ]
        if actionable:
            headline = (
                f"{cfg.agent.name}: {len(actionable)} flagged finding(s) "
                f"({len(critical)} critical), {pending_approvals} pending approval(s)"
            )
            summary = (
                f"Deterministic rule sweep evaluated {len(records)} monitored record(s) with 0 LLM calls. "
                f"Found {len(actionable)} finding(s) ({len(critical)} critical) and "
                f"{pending_approvals} item(s) awaiting operator review."
            )
        else:
            headline = f"{cfg.agent.name}: All {len(records)} record(s) within policy bounds"
            summary = (
                f"Deterministic rule sweep evaluated {len(records)} monitored record(s) with 0 LLM calls. "
                f"No threshold breaches were detected ({pending_approvals} pending approval(s))."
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
    if not thread_id and isinstance(current_state.get("ui_context"), dict):
        thread_id = current_state["ui_context"].get("thread_id")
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

        trace_token = start_tool_trace()
        try:
            result = _orig_invoke(current_state, config=eff_config if eff_config else None)
            tool_trace = get_tool_trace()
        finally:
            reset_tool_trace(trace_token)

        if result.get("llm_fallback") is True:
            fallback_text = _deterministic_fallback_summary(prompt)
            result["response"] = fallback_text
            result["final_output"] = fallback_text

        artifacts = extract_answer_artifacts(result)
        artifacts["tool_trace"] = tool_trace
        result["tool_trace"] = tool_trace
        result["artifacts"] = artifacts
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
