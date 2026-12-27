"""MCP client with thread-safe per-response Tool Chain recording."""

from __future__ import annotations

import contextvars
import json
import os
import subprocess
import sys
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

from valqora import tool
from valqora.telemetry import span

from infra.config import AGENT_ROOT, RuntimeConfig, load_config
from infra.database import DatabaseAdapter, get_database
from infra.memory import MemoryAdapter, get_memory
from mcp.server import TOOLS_SPEC, dispatch_jsonrpc

# Per-request Tool Chain collector bound via contextvars so concurrent `/ask` calls never collide.
_ACTIVE_TRACE: contextvars.ContextVar[Optional[List[Dict[str, Any]]]] = contextvars.ContextVar(
    "data_insights_tool_trace",
    default=None,
)


def start_tool_trace() -> contextvars.Token:
    return _ACTIVE_TRACE.set([])


def get_tool_trace() -> List[Dict[str, Any]]:
    cur = _ACTIVE_TRACE.get()
    return list(cur) if cur is not None else []


def reset_tool_trace(token: contextvars.Token) -> None:
    _ACTIVE_TRACE.reset(token)


def _summarize_tool_result(name: str, result: Any, error: str = "") -> str:
    if error:
        return f"Error: {error[:140]}"
    if not isinstance(result, dict):
        return "Completed"
    if name == "query_domain_sql":
        return f"{result.get('rows_returned', len(result.get('data') or []))} rows returned ({result.get('provider', 'db')})"
    if name == "search_documents":
        return f"{result.get('count', len(result.get('citations') or []))} citation(s) matched"
    if name == "get_data_dictionary":
        return f"{result.get('count', len(result.get('entries') or []))} column definition(s)"
    if name == "list_data_sources":
        return f"{len(result.get('tables') or [])} tables, {len(result.get('documents') or [])} documents"
    if name == "fetch_live_fx_rates":
        rates = result.get("rates") or {}
        if "NGN" in rates:
            return f"1 {result.get('base', 'USD')} = {rates['NGN']} NGN"
        return str(result.get("status") or "OK")
    if name == "fetch_city_weather":
        return f"{result.get('city', '')}: {result.get('advisory', result.get('status', 'OK'))}"
    if name == "check_openfda_recalls":
        notices = result.get("notices") or []
        if notices:
            ongoing = sum(1 for n in notices if isinstance(n, dict) and str(n.get("status") or "").lower() == "ongoing")
            return f"{ongoing} ongoing ({len(notices)} total notice(s))"
        return f"{result.get('active_recalls_count', 0)} recall notice(s)"
    if name == "query_nibss_tsq":
        tx = result.get("transaction")
        return f"{tx.get('status', 'found')}" if isinstance(tx, dict) else "Not found"
    return str(result.get("status") or "OK")


def _sanitize_args(args: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if isinstance(v, str) and len(v) > 260:
            out[k] = v[:257] + "..."
        else:
            out[k] = v
    return out


def _record_step(name: str, args: Dict[str, Any], duration_ms: float, status: str, summary: str) -> None:
    trace = _ACTIVE_TRACE.get()
    if trace is None:
        return
    trace.append(
        {
            "step": len(trace) + 1,
            "tool": name,
            "arguments": _sanitize_args(args),
            "duration_ms": round(duration_ms, 2),
            "status": status,
            "summary": summary,
        }
    )


def load_servers_registry(config: Optional[RuntimeConfig] = None) -> Dict[str, Any]:
    cfg = config or load_config()
    path = cfg.resolve_path(cfg.mcp.servers_config)
    if not path.exists():
        return {"inbuilt": {"name": "data-insights-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}
    text = path.read_text(encoding="utf-8")
    if yaml is not None:
        parsed = yaml.safe_load(text)
        if isinstance(parsed, dict):
            return parsed
    return {"inbuilt": {"name": "data-insights-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}


class MCPClient:
    """Client routing tool calls to standalone `mcp/server.py` and recording tool chains."""

    def __init__(
        self,
        *,
        config: Optional[RuntimeConfig] = None,
        db: Optional[DatabaseAdapter] = None,
        memory: Optional[MemoryAdapter] = None,
    ) -> None:
        self.config = config or load_config()
        self.db = db or get_database(self.config)
        self.memory = memory or get_memory(self.config)
        self.registry = load_servers_registry(self.config)

    def list_tools(self) -> List[Dict[str, Any]]:
        resp = dispatch_jsonrpc(
            {"jsonrpc": "2.0", "id": "list", "method": "tools/list", "params": {}},
            db=self.db,
            config=self.config,
            memory=self.memory,
            transport=self.config.mcp.transport,
        )
        return list(((resp or {}).get("result") or {}).get("tools") or TOOLS_SPEC)

    def external_servers_status(self) -> List[Dict[str, Any]]:
        entries = self.registry.get("external") or []
        out: List[Dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            url_env = str(entry.get("url_env") or "")
            url = (os.getenv(url_env) or str(entry.get("url") or "")).strip() if url_env else str(entry.get("url") or "").strip()
            out.append(
                {
                    "name": str(entry.get("name") or "external-mcp"),
                    "enabled": bool(entry.get("enabled", False)),
                    "transport": str(entry.get("transport") or "http"),
                    "configured": bool(url),
                    "description": str(entry.get("description") or ""),
                }
            )
        return out

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(arguments or {})
        transport = self.config.mcp.transport
        req = {
            "jsonrpc": "2.0",
            "id": f"call-{name}",
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }
        t0 = time.perf_counter()
        status = "OK"
        result: Dict[str, Any] = {}
        err_msg = ""
        try:
            with span(f"mcp.client.{name}", service="agent", kind="CLIENT", attributes={"mcp.tool.name": name, "mcp.transport": transport}):
                if transport == "stdio":
                    result = self._call_stdio(req)
                elif transport == "sse" and os.getenv("VALQORA_MCP_REMOTE") == "1":
                    inbuilt_url = str((self.registry.get("inbuilt") or {}).get("url") or f"http://127.0.0.1:{self.config.mcp.port}/mcp")
                    result = self._call_http(inbuilt_url, req)
                else:
                    resp = dispatch_jsonrpc(
                        req,
                        db=self.db,
                        config=self.config,
                        memory=self.memory,
                        transport="inprocess",
                    )
                    result = self._unwrap_rpc_response(resp)
            if isinstance(result, dict) and result.get("status") == "UNAVAILABLE":
                status = "UNAVAILABLE"
            return result
        except Exception as exc:
            status = "ERROR"
            err_msg = str(exc)
            raise
        finally:
            dur_ms = (time.perf_counter() - t0) * 1000.0
            _record_step(name, args, dur_ms, status, _summarize_tool_result(name, result, error=err_msg))

    def _call_stdio(self, req: Dict[str, Any]) -> Dict[str, Any]:
        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{AGENT_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(AGENT_ROOT)
        proc = subprocess.run(
            [sys.executable, "-m", "mcp.server", "--stdio"],
            input=json.dumps(req) + "\n",
            capture_output=True,
            text=True,
            cwd=str(AGENT_ROOT),
            env=env,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"MCP stdio server failed ({proc.returncode}): {proc.stderr.strip()}")
        for line in proc.stdout.splitlines():
            if line.strip():
                return self._unwrap_rpc_response(json.loads(line))
        raise RuntimeError("MCP stdio server returned empty output.")

    def _call_http(self, url: str, req: Dict[str, Any], *, bearer_token: str = "") -> Dict[str, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        http_req = urllib.request.Request(
            url,
            data=json.dumps(req).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(http_req, timeout=15.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return self._unwrap_rpc_response(payload)

    @staticmethod
    def _unwrap_rpc_response(resp: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not resp:
            return {}
        if "error" in resp:
            err = resp["error"]
            raise ValueError(str(err.get("message") if isinstance(err, dict) else err))
        result = resp.get("result") or {}
        if result.get("isError"):
            content = result.get("content") or [{}]
            msg = content[0].get("text") if isinstance(content[0], dict) else str(result)
            raise PermissionError(msg)
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and content[0].get("text"):
            return json.loads(content[0]["text"])
        return result

    def build_tools(self) -> Dict[str, Callable[..., Any]]:
        client = self

        @tool(name="list_records", description="List operational records, optionally filtered by status.")
        def list_records(status: str = "", limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("list_records", {"status": status, "limit": limit})

        @tool(name="get_record", description="Fetch a single operational record by exact ID.")
        def get_record(record_id: str) -> Dict[str, Any]:
            return client.call_tool("get_record", {"record_id": record_id})

        @tool(name="evaluate_domain_rules", description="Run deterministic 0-LLM rules across records.")
        def evaluate_domain_rules() -> Dict[str, Any]:
            return client.call_tool("evaluate_domain_rules", {})

        @tool(name="query_domain_sql", description="Execute a validated read-only SQL SELECT/WITH/EXPLAIN query.")
        def query_domain_sql(sql: str, limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("query_domain_sql", {"sql": sql, "limit": limit})

        @tool(name="get_runtime_status", description="Inspect current runtime configuration.")
        def get_runtime_status() -> Dict[str, Any]:
            return client.call_tool("get_runtime_status", {})

        @tool(name="list_data_sources", description="List structured tables and indexed unstructured documents.")
        def list_data_sources() -> Dict[str, Any]:
            return client.call_tool("list_data_sources", {})

        @tool(name="get_data_dictionary", description="Return column schemas, samples, descriptions, and aliases.")
        def get_data_dictionary(table_name: str = "") -> Dict[str, Any]:
            return client.call_tool("get_data_dictionary", {"table_name": table_name})

        @tool(name="search_documents", description="Search indexed unstructured documents and return cited excerpts.")
        def search_documents(query: str, category: str = "", limit: int = 5) -> Dict[str, Any]:
            return client.call_tool("search_documents", {"query": query, "category": category, "limit": limit})

        @tool(name="fetch_live_fx_rates", description="Fetch live FX rates (NGN, USD, GBP, EUR).")
        def fetch_live_fx_rates(base: str = "USD") -> Dict[str, Any]:
            return client.call_tool("fetch_live_fx_rates", {"base": base})

        @tool(name="query_nibss_tsq", description="Query NIP/POS transaction status and EDMS SLA deadline.")
        def query_nibss_tsq(tx_ref: str) -> Dict[str, Any]:
            return client.call_tool("query_nibss_tsq", {"tx_ref": tx_ref})

        @tool(name="fetch_city_weather", description="Fetch live weather & dispatch advisory for a Nigerian hub.")
        def fetch_city_weather(city: str = "Lagos") -> Dict[str, Any]:
            return client.call_tool("fetch_city_weather", {"city": city})

        @tool(name="check_openfda_recalls", description="Check FDA Drug Enforcement feed for active recalls.")
        def check_openfda_recalls(drug_name: str, limit: int = 5) -> Dict[str, Any]:
            return client.call_tool("check_openfda_recalls", {"drug_name": drug_name, "limit": limit})

        return {
            "list_records": list_records,
            "get_record": get_record,
            "evaluate_domain_rules": evaluate_domain_rules,
            "query_domain_sql": query_domain_sql,
            "get_runtime_status": get_runtime_status,
            "list_data_sources": list_data_sources,
            "get_data_dictionary": get_data_dictionary,
            "search_documents": search_documents,
            "fetch_live_fx_rates": fetch_live_fx_rates,
            "query_nibss_tsq": query_nibss_tsq,
            "fetch_city_weather": fetch_city_weather,
            "check_openfda_recalls": check_openfda_recalls,
        }
