"""
Standalone MCP JSON-RPC 2.0 Server (stdio + HTTP/SSE transports) for Field Ticket Auditor.
Instrumented with `service="mcp-server"` OTel spans via `valqora.telemetry.record_otel_span`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from valqora.telemetry import init_otel_telemetry, record_otel_span

from agent.domain.drafting import draft_ticket_communication
from agent.domain.rules import audit_all_tickets, compute_kpis
from infra.config import RuntimeConfig, load_config
from infra.database import DatabaseAdapter, get_database
from infra.memory import MemoryAdapter, get_memory

init_otel_telemetry(service_name="mcp-server")

PROTOCOL_VERSION = "2024-11-05"

TOOLS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "list_tickets",
        "description": "List audited vendor field tickets optionally filtered by workflow status or vendor ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "Optional status (open, flagged, approved, disputed, revision_requested)."},
                "vendor_id": {"type": "string", "description": "Optional vendor ID (e.g. VND-PWS)."},
                "limit": {"type": "integer", "default": 50},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_ticket",
        "description": "Fetch a single field ticket with full line-by-line MSA comparison, variance receipt, and findings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string", "description": "Exact field ticket ID (e.g. FT-2026-8801)."},
            },
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "audit_all_tickets",
        "description": "Run deterministic 0-LLM audit rules across all tickets, MSA schedules, and AFE/PO budgets.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_msa_rates",
        "description": "Return contracted Master Service Agreement (MSA) rate schedule items.",
        "inputSchema": {
            "type": "object",
            "properties": {"vendor_id": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_afe_budgets",
        "description": "Return active AFE/PO budget caps and live utilization percentages.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "draft_dispute_letter",
        "description": "Draft a structured dispute letter or supervisor summary for a specific field ticket.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string"},
                "kind": {"type": "string", "enum": ["dispute", "summary"], "default": "dispute"},
            },
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "query_domain_sql",
        "description": "Execute a validated read-only SQL query (SELECT/WITH/EXPLAIN only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_runtime_status",
        "description": "Return active agent mode, Data/Memory providers, and MCP boundary configuration.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _audited_bundle(database: DatabaseAdapter):
    tickets = database.list_tickets(limit=500)
    msa_rates = database.list_msa_rates()
    afe_budgets = database.list_afe_budgets()
    return audit_all_tickets(tickets, msa_rates, afe_budgets)


def execute_tool(
    name: str,
    arguments: Optional[Dict[str, Any]] = None,
    *,
    db: Optional[DatabaseAdapter] = None,
    config: Optional[RuntimeConfig] = None,
    memory: Optional[MemoryAdapter] = None,
    transport: str = "jsonrpc",
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    start_ms = int(time.time() * 1000)
    status = "OK"
    err_msg = ""
    args = dict(arguments or {})
    cfg = config or load_config()
    database = db or get_database(cfg)

    try:
        if name == "list_tickets":
            audited, _, _ = _audited_bundle(database)
            st = str(args.get("status") or "").strip().lower()
            vnd = str(args.get("vendor_id") or "").strip().upper()
            limit = max(1, min(int(args.get("limit", 50)), 200))
            if st:
                audited = [t for t in audited if str(t["workflow_status"]).lower() == st]
            if vnd:
                audited = [t for t in audited if str(t["vendor_id"]).upper() == vnd]
            return {
                "status": "SUCCESS",
                "provenance": "MSA Rate Sheet & Field Ticket Data",
                "count": len(audited[:limit]),
                "tickets": audited[:limit],
            }

        if name == "get_ticket":
            tid = str(args.get("ticket_id") or "").strip()
            if not tid:
                raise ValueError("Parameter 'ticket_id' is required.")
            audited, _, _ = _audited_bundle(database)
            found = next((t for t in audited if t["ticket_id"] == tid), None)
            if found is None:
                return {
                    "status": "NOT_FOUND",
                    "ticket_id": tid,
                    "provenance": "MSA Rate Sheet & Field Ticket Data",
                    "ticket": None,
                }
            return {
                "status": "SUCCESS",
                "provenance": "MSA Rate Sheet & Field Ticket Data",
                "ticket": found,
            }

        if name == "audit_all_tickets":
            audited, findings, afe_util = _audited_bundle(database)
            kpis = compute_kpis(audited, afe_util)
            return {
                "status": "SUCCESS",
                "provenance": "MSA Rate Sheet & Field Ticket Data",
                "kpis": kpis,
                "findings": findings,
                "afe_budgets": afe_util,
                "ticket_count": len(audited),
            }

        if name == "get_msa_rates":
            rates = database.list_msa_rates()
            vnd = str(args.get("vendor_id") or "").strip().upper()
            if vnd:
                rates = [r for r in rates if str(r["vendor_id"]).upper() == vnd]
            return {
                "status": "SUCCESS",
                "provenance": "MSA Rate Sheet",
                "count": len(rates),
                "rates": rates,
            }

        if name == "get_afe_budgets":
            _, _, afe_util = _audited_bundle(database)
            return {
                "status": "SUCCESS",
                "provenance": "AFE / PO Budget Ledger",
                "count": len(afe_util),
                "budgets": afe_util,
            }

        if name == "draft_dispute_letter":
            tid = str(args.get("ticket_id") or "").strip()
            kind = str(args.get("kind") or "dispute").strip().lower()
            if not tid:
                raise ValueError("Parameter 'ticket_id' is required.")
            audited, _, _ = _audited_bundle(database)
            found = next((t for t in audited if t["ticket_id"] == tid), None)
            if found is None:
                return {"status": "NOT_FOUND", "ticket_id": tid, "draft": None}
            draft = draft_ticket_communication(found, kind=kind, model=cfg.agent.model)
            return {"status": "SUCCESS", "draft": draft}

        if name == "query_domain_sql":
            sql = str(args.get("sql") or "").strip()
            limit = max(1, min(int(args.get("limit", 50)), 200))
            res = database.execute_safe_query(sql, max_rows=limit)
            res["provenance"] = "MSA Rate Sheet & Field Ticket Data"
            return res

        if name == "get_runtime_status":
            mem = memory or get_memory(cfg)
            return {
                "status": "SUCCESS",
                "agent": {
                    "name": cfg.agent.name,
                    "slug": cfg.agent.slug,
                    "mode": cfg.agent.mode,
                    "model": cfg.agent.model,
                },
                "data": database.status_summary(),
                "memory": mem.status_summary(),
                "mcp": {
                    "expose_server": cfg.mcp.expose_server,
                    "transport": cfg.mcp.transport,
                    "tools": [t["name"] for t in TOOLS_SPEC],
                },
            }

        status = "ERROR"
        err_msg = f"Unknown MCP tool: {name}"
        raise ValueError(err_msg)
    except Exception as exc:
        status = "ERROR"
        err_msg = str(exc)
        raise
    finally:
        record_otel_span(
            name=f"mcp.tool.{name}",
            service="mcp-server",
            kind="TOOL",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            status=status,
            message=err_msg or f"MCP server executed '{name}'",
            attributes={
                "mcp.tool.name": str(name),
                "mcp.transport": transport,
                "nat.step.type": "mcp_tool_call",
            },
            start_time_unix_ms=start_ms,
        )


def dispatch_jsonrpc(
    request: Dict[str, Any],
    *,
    db: Optional[DatabaseAdapter] = None,
    config: Optional[RuntimeConfig] = None,
    memory: Optional[MemoryAdapter] = None,
    transport: str = "jsonrpc",
) -> Optional[Dict[str, Any]]:
    req_id = request.get("id")
    method = str(request.get("method") or "").strip()
    params = request.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "field-ticket-auditor-mcp", "version": "1.0.0"},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "").strip()
        tool_args = params.get("arguments") or {}
        if not tool_name:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Missing required parameter 'name'."},
            }
        try:
            result = execute_tool(
                tool_name,
                tool_args,
                db=db,
                config=config,
                memory=memory,
                transport=transport,
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, default=str)}],
                    "structuredContent": result,
                    "isError": False,
                },
            }
        except PermissionError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }
        except ValueError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_stdio_server() -> None:
    cfg = load_config()
    db = get_database(cfg)
    mem = get_memory(cfg)
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue
        resp = dispatch_jsonrpc(req, db=db, config=cfg, memory=mem, transport="stdio")
        if resp is not None:
            sys.stdout.write(json.dumps(resp, default=str) + "\n")
            sys.stdout.flush()


def create_http_server(
    host: str = "127.0.0.1",
    port: int = 9090,
    *,
    db: Optional[DatabaseAdapter] = None,
    config: Optional[RuntimeConfig] = None,
    memory: Optional[MemoryAdapter] = None,
) -> ThreadingHTTPServer:
    cfg = config or load_config()
    database = db or get_database(cfg)
    mem = memory or get_memory(cfg)

    class _MCPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return None

        def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, default=str).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/healthz":
                self._send_json(200, {"status": "ok", "service": "mcp-server"})
                return
            if self.path == "/sse":
                event = "event: endpoint\ndata: /messages\n\n".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(event)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(event)
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in ("/mcp", "/messages"):
                self._send_json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length)
            try:
                req = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}})
                return
            resp = dispatch_jsonrpc(req, db=database, config=cfg, memory=mem, transport="http")
            if resp is None:
                self._send_json(202, {"status": "accepted"})
            else:
                self._send_json(200, resp)

    class _MCPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return _MCPServer((host, port), _MCPHandler)


def main() -> int:
    parser = argparse.ArgumentParser(description="Field Ticket Auditor standalone MCP Server")
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--http", "--sse", dest="http_mode", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9090)
    args = parser.parse_args()

    if args.http_mode:
        srv = create_http_server(host=args.host, port=args.port)
        sys.stderr.write(f"mcp-server: listening on {srv.server_address[0]}:{srv.server_address[1]}\n")
        sys.stderr.flush()
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.shutdown()
            srv.server_close()
        return 0

    run_stdio_server()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
