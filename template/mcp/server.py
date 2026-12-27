"""
Standalone MCP JSON-RPC 2.0 Server (stdio + HTTP/SSE transports).
Instrumented with `service="mcp-server"` OTel spans via `valqora.telemetry.record_otel_span`.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from valqora.telemetry import init_otel_telemetry, record_otel_span

from agent.domain.rules import compute_kpis, evaluate_record, evaluate_records
from infra.config import RuntimeConfig, load_config
from infra.database import DatabaseAdapter, get_database
from infra.memory import MemoryAdapter, get_memory
from infra.sources import SourcesStore

init_otel_telemetry(service_name="mcp-server")

PROTOCOL_VERSION = "2024-11-05"

TOOLS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "list_records",
        "description": "List operational records filtered optionally by status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "Optional status filter (open, flagged, approved, resolved)."},
                "limit": {"type": "integer", "default": 50, "description": "Maximum rows to return."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_record",
        "description": "Fetch a single operational record by exact ID with its deterministic rule finding.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Exact record identifier (e.g. REC-1001)."},
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "evaluate_domain_rules",
        "description": "Evaluate deterministic 0-LLM rules across all records and return KPIs and findings.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "query_domain_sql",
        "description": "Execute a validated read-only SQL query (SELECT/WITH/EXPLAIN only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "Read-only SQL SELECT/WITH/EXPLAIN statement."},
                "limit": {"type": "integer", "default": 50, "description": "Maximum rows to return."},
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_runtime_status",
        "description": "Return active mode, Data provider, Memory provider, and MCP boundary configuration.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "list_data_sources",
        "description": "List active structured tables (inbuilt + uploaded CSV) and indexed unstructured documents.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_data_dictionary",
        "description": "Return auto-profiled column schemas, sample values, descriptions, and business aliases.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "table_name": {"type": "string", "description": "Optional table name filter."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_documents",
        "description": "Search indexed unstructured documents and return cited excerpts with filenames and sections.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords or question to search across indexed documents."},
                "category": {"type": "string", "description": "Optional document category filter."},
                "limit": {"type": "integer", "default": 5, "description": "Maximum cited chunks to return."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]


def execute_tool(
    name: str,
    arguments: Optional[Dict[str, Any]] = None,
    *,
    db: Optional[DatabaseAdapter] = None,
    config: Optional[RuntimeConfig] = None,
    memory: Optional[MemoryAdapter] = None,
    transport: str = "jsonrpc",
) -> Dict[str, Any]:
    """Execute one MCP tool call and record a `service='mcp-server'` OTel span."""
    t0 = time.perf_counter()
    start_ms = int(time.time() * 1000)
    status = "OK"
    err_msg = ""
    args = dict(arguments or {})
    cfg = config or load_config()
    database = db or get_database(cfg)

    try:
        if name == "list_records":
            limit = max(1, min(int(args.get("limit", 50)), 200))
            status_filter = str(args.get("status") or "").strip().lower()
            rows = database.list_records(limit=limit)
            if status_filter:
                rows = [r for r in rows if str(r.get("status", "")).lower() == status_filter]
            return {
                "status": "SUCCESS",
                "count": len(rows),
                "provenance": "Domain Data",
                "records": rows,
            }

        if name == "get_record":
            record_id = str(args.get("record_id") or "").strip()
            if not record_id:
                raise ValueError("Parameter 'record_id' is required.")
            rec = database.get_record(record_id)
            if rec is None:
                return {
                    "status": "NOT_FOUND",
                    "record_id": record_id,
                    "provenance": "Domain Data",
                    "record": None,
                }
            return {
                "status": "SUCCESS",
                "provenance": "Domain Data",
                "record": rec,
                "finding": evaluate_record(rec).to_dict(),
            }

        if name == "evaluate_domain_rules":
            rows = database.list_records(limit=200)
            findings = evaluate_records(rows)
            kpis = compute_kpis(rows, findings)
            return {
                "status": "SUCCESS",
                "provenance": "Domain Data",
                "kpis": kpis,
                "findings": findings,
            }

        if name == "query_domain_sql":
            sql = str(args.get("sql") or "").strip()
            limit = max(1, min(int(args.get("limit", 50)), 200))
            res = database.execute_safe_query(sql, max_rows=limit)
            res["query"] = sql
            res["provenance"] = "Domain Data"
            return res

        if name == "get_runtime_status":
            mem = memory or get_memory(cfg)
            return {
                "status": "SUCCESS",
                "provenance": "Domain Data",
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

        if name == "list_data_sources":
            src = SourcesStore(cfg, db=database)
            summary = src.list_sources()
            return {
                "status": "SUCCESS",
                "provenance": "Domain Data",
                **summary,
            }

        if name == "get_data_dictionary":
            src = SourcesStore(cfg, db=database)
            tname = str(args.get("table_name") or "").strip()
            entries = src.get_data_dictionary(table_name=tname)
            return {
                "status": "SUCCESS",
                "provenance": "Domain Data",
                "count": len(entries),
                "entries": entries,
            }

        if name == "search_documents":
            src = SourcesStore(cfg, db=database)
            query = str(args.get("query") or "").strip()
            if not query:
                raise ValueError("Parameter 'query' is required.")
            cat = str(args.get("category") or "").strip()
            limit = max(1, min(int(args.get("limit", 5)), 20))
            citations = src.search_documents(query, category=cat, limit=limit)
            return {
                "status": "SUCCESS",
                "provenance": "Indexed Documents",
                "query": query,
                "count": len(citations),
                "citations": citations,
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
    """Process one MCP JSON-RPC 2.0 request and return a JSON-RPC 2.0 response (None for notifications)."""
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
                "serverInfo": {"name": "valqora-agent-mcp-server", "version": "1.0.0"},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOLS_SPEC},
        }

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
    """Run newline-delimited JSON-RPC 2.0 MCP loop over stdin/stdout."""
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
    """Create standalone HTTP/SSE MCP server (`GET /healthz`, `GET /sse`, `POST /mcp`, `POST /messages`)."""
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
    parser = argparse.ArgumentParser(description="Valqora standalone MCP Server")
    parser.add_argument("--stdio", action="store_true", help="Run JSON-RPC over stdin/stdout (default).")
    parser.add_argument("--http", "--sse", dest="http_mode", action="store_true", help="Run standalone HTTP/SSE MCP server.")
    parser.add_argument("--host", default="0.0.0.0", help="HTTP listen host.")
    parser.add_argument("--port", type=int, default=9090, help="HTTP listen port.")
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
