"""Integration tests for standalone `mcp/server.py` (JSON-RPC, HTTP/SSE, stdio, OTel spans)."""

import json
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from valqora.telemetry import get_otel_spans

from infra.config import AGENT_ROOT, AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig
from infra.database import DatabaseAdapter
from infra.memory import MemoryAdapter
from mcp.server import create_http_server, dispatch_jsonrpc


def _make_deps(tmp_path: Path):
    cfg = RuntimeConfig(
        agent=AgentConfig(name="MCP Test", slug="mcp-test", mode="hitl-approval"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    return cfg, DatabaseAdapter(cfg), MemoryAdapter(cfg)


def test_mcp_jsonrpc_dispatch_and_otel_spans(tmp_path: Path) -> None:
    cfg, db, mem = _make_deps(tmp_path)

    init_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, db=db, config=cfg, memory=mem)
    assert init_resp["result"]["serverInfo"]["name"] == "valqora-agent-mcp-server"

    list_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, db=db, config=cfg, memory=mem)
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "list_records",
        "get_record",
        "evaluate_domain_rules",
        "query_domain_sql",
        "get_runtime_status",
        "list_data_sources",
        "get_data_dictionary",
        "search_documents",
    } <= tool_names

    src_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "list_data_sources", "arguments": {}}},
        db=db,
        config=cfg,
        memory=mem,
    )
    assert src_resp["result"]["isError"] is False
    assert src_resp["result"]["structuredContent"]["status"] == "SUCCESS"
    assert len(src_resp["result"]["structuredContent"]["documents"]) >= 1

    dict_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "get_data_dictionary", "arguments": {"table_name": "records"}}},
        db=db,
        config=cfg,
        memory=mem,
    )
    assert dict_resp["result"]["isError"] is False
    assert dict_resp["result"]["structuredContent"]["count"] >= 5

    doc_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "search_documents", "arguments": {"query": "escalation threshold"}}},
        db=db,
        config=cfg,
        memory=mem,
    )
    assert doc_resp["result"]["isError"] is False
    assert doc_resp["result"]["structuredContent"]["provenance"] == "Indexed Documents"
    assert len(doc_resp["result"]["structuredContent"]["citations"]) >= 1

    call_resp = dispatch_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_record", "arguments": {"record_id": "REC-1001"}},
        },
        db=db,
        config=cfg,
        memory=mem,
    )
    assert call_resp["result"]["isError"] is False
    assert call_resp["result"]["structuredContent"]["record"]["id"] == "REC-1001"

    blocked_sql = dispatch_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "query_domain_sql", "arguments": {"sql": "DROP TABLE records"}},
        },
        db=db,
        config=cfg,
        memory=mem,
    )
    assert blocked_sql["result"]["isError"] is True

    spans = get_otel_spans(50)
    assert any(s["service"] == "mcp-server" and s["operation"] == "mcp.tool.get_record" for s in spans)


def test_mcp_http_server_roundtrip(tmp_path: Path) -> None:
    cfg, db, mem = _make_deps(tmp_path)
    srv = create_http_server(host="127.0.0.1", port=0, db=db, config=cfg, memory=mem)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3.0) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["service"] == "mcp-server"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "evaluate_domain_rules", "arguments": {}}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            assert body["result"]["structuredContent"]["status"] == "SUCCESS"
    finally:
        srv.shutdown()
        srv.server_close()


def test_mcp_stdio_transport_subprocess(tmp_path: Path) -> None:
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONPATH": str(AGENT_ROOT), "VALQORA_SQLITE_DB": str(tmp_path / "stdio_state.db"), "VALQORA_MEMORY_DB": str(tmp_path / "stdio_ckpt.db")}
    # Include current sys.path entries so `valqora` SDK is resolvable inside subprocess
    env["PYTHONPATH"] = f"{AGENT_ROOT}:{':'.join(p for p in sys.path if p)}"
    proc = subprocess.run(
        [sys.executable, "-m", "mcp.server", "--stdio"],
        input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n",
        capture_output=True,
        text=True,
        cwd=str(AGENT_ROOT),
        env=env,
        timeout=15,
        check=True,
    )
    resp = json.loads(proc.stdout.strip().splitlines()[0])
    assert len(resp["result"]["tools"]) >= 5
