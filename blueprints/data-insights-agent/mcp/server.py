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
import urllib.error
import urllib.parse
import urllib.request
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
    {
        "name": "fetch_live_fx_rates",
        "description": "Fetch live foreign exchange rates (NGN, USD, GBP, EUR) from open.er-api.com.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base": {"type": "string", "default": "USD", "description": "3-letter base currency code (e.g. USD, GBP, EUR)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "query_nibss_tsq",
        "description": "Query transaction status and EDMS dispute SLA deadline for a specific NIP/POS tx_ref.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tx_ref": {"type": "string", "description": "Exact transaction reference (e.g. SYN-TX-000412)."},
            },
            "required": ["tx_ref"],
            "additionalProperties": False,
        },
    },
    {
        "name": "fetch_city_weather",
        "description": "Fetch live weather conditions and dispatch advisory for a Nigerian logistics hub.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "default": "Lagos", "description": "Hub city (Lagos, Abuja, Port Harcourt, Kano, Ibadan)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "check_openfda_recalls",
        "description": "Check FDA Drug Enforcement API for active recalls matching a drug/generic name.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "drug_name": {"type": "string", "description": "Drug or generic name (e.g. insulin glargine, metformin)."},
                "limit": {"type": "integer", "default": 5, "description": "Maximum recall records to return."},
            },
            "required": ["drug_name"],
            "additionalProperties": False,
        },
    },
]

_CITY_COORDS = {
    "lagos": (6.5244, 3.3792),
    "abuja": (9.0765, 7.3986),
    "port harcourt": (4.8156, 7.0498),
    "kano": (12.0022, 8.5920),
    "ibadan": (7.3775, 3.9470),
}


def _http_get_json(url: str, timeout: float = 5.0) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "DataInsightsAgent/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_live_fx_rates(base: str = "USD") -> Dict[str, Any]:
    code = (base or "USD").strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError("Currency 'base' must be a 3-letter ISO code.")
    url = f"https://open.er-api.com/v6/latest/{code}"
    try:
        payload = _http_get_json(url, timeout=5.0)
        rates = payload.get("rates") or {}
        subset = {k: rates[k] for k in ("NGN", "USD", "GBP", "EUR") if k in rates}
        return {
            "status": "SUCCESS",
            "provenance": "External Live API",
            "source": "open.er-api.com",
            "base": code,
            "rates": subset,
            "updated_at": str(payload.get("time_last_update_utc") or ""),
        }
    except Exception as exc:
        return {
            "status": "UNAVAILABLE",
            "provenance": "External Live API",
            "source": "open.er-api.com",
            "base": code,
            "error": str(exc),
        }


def _fetch_city_weather(city: str = "Lagos") -> Dict[str, Any]:
    key = (city or "Lagos").strip().lower()
    if key not in _CITY_COORDS:
        matched = next((c for c in _CITY_COORDS if c in key), "lagos")
    else:
        matched = key
    lat, lon = _CITY_COORDS[matched]
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,precipitation,wind_speed_10m,weather_code"
    )
    try:
        payload = _http_get_json(url, timeout=5.0)
        cur = payload.get("current") or {}
        precip = float(cur.get("precipitation") or 0.0)
        advisory = "Normal dispatch conditions" if precip < 2.0 else "Heavy precipitation — add +24h line-haul buffer"
        return {
            "status": "SUCCESS",
            "provenance": "External Live API",
            "source": "api.open-meteo.com",
            "city": matched.title(),
            "temperature_c": cur.get("temperature_2m"),
            "precipitation_mm": precip,
            "wind_speed_kmh": cur.get("wind_speed_10m"),
            "advisory": advisory,
        }
    except Exception as exc:
        return {
            "status": "UNAVAILABLE",
            "provenance": "External Live API",
            "source": "api.open-meteo.com",
            "city": matched.title(),
            "error": str(exc),
        }


def _check_openfda_recalls(drug_name: str, limit: int = 5) -> Dict[str, Any]:
    q = (drug_name or "").strip()
    if not q:
        raise ValueError("Parameter 'drug_name' is required.")
    cap = max(1, min(int(limit or 5), 10))
    safe_term = urllib.parse.quote(f'product_description:"{q}"', safe="")
    url = f"https://api.fda.gov/drug/enforcement.json?search={safe_term}&limit={cap}"
    try:
        payload = _http_get_json(url, timeout=5.0)
        results = payload.get("results") or []
        notices = [
            {
                "recall_number": str(r.get("recall_number") or ""),
                "status": str(r.get("status") or ""),
                "classification": str(r.get("classification") or ""),
                "reason": str(r.get("reason_for_recall") or "")[:240],
                "firm": str(r.get("recalling_firm") or ""),
                "report_date": str(r.get("report_date") or ""),
            }
            for r in results[:cap]
            if isinstance(r, dict)
        ]
        return {
            "status": "SUCCESS",
            "provenance": "External Live API",
            "source": "api.fda.gov",
            "drug_name": q,
            "active_recalls_count": len(notices),
            "notices": notices,
        }
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {
                "status": "SUCCESS",
                "provenance": "External Live API",
                "source": "api.fda.gov",
                "drug_name": q,
                "active_recalls_count": 0,
                "notices": [],
            }
        return {
            "status": "UNAVAILABLE",
            "provenance": "External Live API",
            "source": "api.fda.gov",
            "drug_name": q,
            "error": f"HTTP {exc.code}",
        }
    except Exception as exc:
        return {
            "status": "UNAVAILABLE",
            "provenance": "External Live API",
            "source": "api.fda.gov",
            "drug_name": q,
            "error": str(exc),
        }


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

        if name == "fetch_live_fx_rates":
            return _fetch_live_fx_rates(base=str(args.get("base") or "USD"))

        if name == "query_nibss_tsq":
            tx_ref = str(args.get("tx_ref") or "").strip()
            if not tx_ref:
                raise ValueError("Parameter 'tx_ref' is required.")
            safe_ref = tx_ref.replace("'", "''")
            tx_res = database.execute_safe_query(
                f"SELECT tx_ref, switch_name, channel, amount_ngn, response_code, status, created_at FROM transactions_nip_pos WHERE tx_ref = '{safe_ref}' LIMIT 1",
                max_rows=1,
            )
            disp_res = database.execute_safe_query(
                f"SELECT dispute_id, dispute_type, status, sla_due_at FROM disputes_edms WHERE tx_ref = '{safe_ref}' LIMIT 5",
                max_rows=5,
            )
            rows = tx_res.get("data") or []
            return {
                "status": "SUCCESS" if rows else "NOT_FOUND",
                "provenance": "Domain Data",
                "tx_ref": tx_ref,
                "transaction": rows[0] if rows else None,
                "disputes": disp_res.get("data") or [],
            }

        if name == "fetch_city_weather":
            return _fetch_city_weather(city=str(args.get("city") or "Lagos"))

        if name == "check_openfda_recalls":
            return _check_openfda_recalls(
                drug_name=str(args.get("drug_name") or ""),
                limit=int(args.get("limit", 5)),
            )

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
