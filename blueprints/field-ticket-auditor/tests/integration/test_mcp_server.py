"""Integration tests for standalone MCP JSON-RPC 2.0 server (`mcp/server.py`)."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from infra.config import load_config
from infra.database import DatabaseAdapter
from infra.memory import MemoryAdapter
from mcp.server import create_http_server, dispatch_jsonrpc


def test_mcp_jsonrpc_tools_and_sql_guardrail(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("STATE_DB_PATH", str(tmp_path / "mcp_state.db"))
    monkeypatch.setenv("VALQORA_MEMORY_DB", str(tmp_path / "mcp_mem.db"))
    cfg = load_config()
    db = DatabaseAdapter(cfg)
    mem = MemoryAdapter(cfg)

    init_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, db=db, config=cfg, memory=mem)
    assert init_resp["result"]["serverInfo"]["name"] == "field-ticket-auditor-mcp"

    list_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, db=db, config=cfg, memory=mem)
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"list_tickets", "get_ticket", "audit_all_tickets", "draft_dispute_letter", "query_domain_sql"} <= tool_names

    get_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_ticket", "arguments": {"ticket_id": "FT-2026-8803"}}},
        db=db,
        config=cfg,
        memory=mem,
    )
    sc = get_resp["result"]["structuredContent"]
    assert sc["ticket"]["variance_usd"] == 3200.0
    assert "DUPLICATE_STANDBY_BILLING" in sc["ticket"]["anomaly_codes"]

    bad_sql_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "query_domain_sql", "arguments": {"sql": "DELETE FROM field_tickets"}}},
        db=db,
        config=cfg,
        memory=mem,
    )
    assert bad_sql_resp["result"]["isError"] is True


def test_mcp_http_healthz_and_endpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("STATE_DB_PATH", str(tmp_path / "mcp_http.db"))
    monkeypatch.setenv("VALQORA_MEMORY_DB", str(tmp_path / "mcp_http_mem.db"))
    cfg = load_config()
    srv = create_http_server(host="127.0.0.1", port=0, db=DatabaseAdapter(cfg), config=cfg, memory=MemoryAdapter(cfg))
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3.0) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["service"] == "mcp-server"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_afe_budgets", "arguments": {}}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            assert body["result"]["structuredContent"]["count"] == 4
    finally:
        srv.shutdown()
        srv.server_close()
