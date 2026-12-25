"""Integration tests for standalone MCP server JSON-RPC 2.0 (stdio + HTTP/SSE + OTel spans)."""

import json
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from valqora.telemetry import get_otel_spans

from infra.config import AGENT_ROOT, DataConfig, RuntimeConfig
from infra.database import DatabaseAdapter
from infra.memory import MemoryAdapter
from mcp.server import create_http_server, dispatch_jsonrpc


def _make_adapters():
    tmp = Path(tempfile.mkdtemp(prefix="vq-sup-mcp-"))
    cfg = RuntimeConfig(data=DataConfig(provider="inbuilt", sqlite_path=str(tmp / "state.db")))
    return cfg, DatabaseAdapter(cfg), MemoryAdapter(cfg)


def test_mcp_jsonrpc_dispatch_and_otel_spans() -> None:
    cfg, db, mem = _make_adapters()
    init_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, db=db, config=cfg, memory=mem)
    assert init_resp["result"]["serverInfo"]["name"] == "valqora-agent-mcp-server"

    list_resp = dispatch_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, db=db, config=cfg, memory=mem)
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "evaluate_domain_rules" in tool_names

    call_resp = dispatch_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_record", "arguments": {"record_id": "SUP-2041"}},
        },
        db=db,
        config=cfg,
        memory=mem,
    )
    assert call_resp["result"]["isError"] is False
    assert call_resp["result"]["structuredContent"]["record"]["id"] == "SUP-2041"

    spans = get_otel_spans(limit=50)
    assert any(s["service"] == "mcp-server" for s in spans)


def test_mcp_http_server_roundtrip() -> None:
    cfg, db, mem = _make_adapters()
    srv = create_http_server(host="127.0.0.1", port=0, db=db, config=cfg, memory=mem)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3.0) as r:
            assert json.loads(r.read().decode("utf-8"))["status"] == "ok"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/mcp",
            data=json.dumps(
                {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "evaluate_domain_rules", "arguments": {}}}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3.0) as r:
            payload = json.loads(r.read().decode("utf-8"))
        assert payload["result"]["isError"] is False
        assert len(payload["result"]["structuredContent"]["findings"]) == 10
    finally:
        srv.shutdown()
        srv.server_close()


def test_mcp_stdio_transport_subprocess() -> None:
    req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "mcp.server", "--stdio"],
        cwd=str(AGENT_ROOT),
        input=req,
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    resp = json.loads(proc.stdout.strip())
    assert resp["id"] == 1
    assert len(resp["result"]["tools"]) >= 5
