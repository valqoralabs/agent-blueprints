"""MCP client connecting the agent runtime to `mcp/server.py` and `mcp/servers.yaml`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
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


def load_servers_registry(config: Optional[RuntimeConfig] = None) -> Dict[str, Any]:
    """Load inbuilt and external MCP server entries from `mcp/servers.yaml`."""
    cfg = config or load_config()
    path = cfg.resolve_path(cfg.mcp.servers_config)
    if not path.exists():
        return {"inbuilt": {"name": "valqora-agent-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}
    text = path.read_text(encoding="utf-8")
    if yaml is not None:
        parsed = yaml.safe_load(text)
        if isinstance(parsed, dict):
            return parsed
    return {"inbuilt": {"name": "valqora-agent-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}


class MCPClient:
    """Client routing tool calls to standalone `mcp/server.py` and configured external MCP servers."""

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
        """Invoke a tool across the configured MCP boundary."""
        args = dict(arguments or {})
        transport = self.config.mcp.transport
        req = {
            "jsonrpc": "2.0",
            "id": f"call-{name}",
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }

        with span(f"mcp.client.{name}", service="agent", kind="CLIENT", attributes={"mcp.tool.name": name, "mcp.transport": transport}):
            if transport == "stdio":
                return self._call_stdio(req)
            if transport == "sse":
                inbuilt_url = str((self.registry.get("inbuilt") or {}).get("url") or f"http://127.0.0.1:{self.config.mcp.port}/mcp")
                if os.getenv("VALQORA_MCP_REMOTE") == "1":
                    return self._call_http(inbuilt_url, req)

            resp = dispatch_jsonrpc(
                req,
                db=self.db,
                config=self.config,
                memory=self.memory,
                transport="inprocess",
            )
            return self._unwrap_rpc_response(resp)

    def call_external_tool(self, server_name: str, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Invoke a tool on an enabled external MCP server declared in `mcp/servers.yaml`."""
        entries = self.registry.get("external") or []
        target = next((e for e in entries if isinstance(e, dict) and e.get("name") == server_name), None)
        if target is None or not target.get("enabled"):
            raise ValueError(f"External MCP server '{server_name}' is not enabled in mcp/servers.yaml.")

        url_env = str(target.get("url_env") or "")
        url = (os.getenv(url_env) or str(target.get("url") or "")).strip()
        if not url:
            raise ValueError(f"External MCP server '{server_name}' has no URL configured ({url_env}).")

        token_env = str(target.get("token_env") or "")
        token = (os.getenv(token_env) or "").strip() if token_env else ""
        req = {
            "jsonrpc": "2.0",
            "id": f"ext-{tool_name}",
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": dict(arguments or {})},
        }
        return self._call_http(url, req, bearer_token=token)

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
        """Build typed `@tool` wrappers bound to this MCP client for `compile_flow`."""
        client = self

        @tool(
            name="list_records",
            description="List operational records from the agent data store, optionally filtered by status.",
        )
        def list_records(status: str = "", limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("list_records", {"status": status, "limit": limit})

        @tool(
            name="get_record",
            description="Fetch a single operational record by exact ID (e.g. REC-1001) and its rule finding.",
        )
        def get_record(record_id: str) -> Dict[str, Any]:
            return client.call_tool("get_record", {"record_id": record_id})

        @tool(
            name="evaluate_domain_rules",
            description="Run deterministic 0-LLM rules across all records to compute KPIs and findings.",
        )
        def evaluate_domain_rules() -> Dict[str, Any]:
            return client.call_tool("evaluate_domain_rules", {})

        @tool(
            name="query_domain_sql",
            description="Execute a read-only SQL SELECT/WITH/EXPLAIN query against the operational database.",
        )
        def query_domain_sql(sql: str, limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("query_domain_sql", {"sql": sql, "limit": limit})

        @tool(
            name="get_runtime_status",
            description="Inspect current agent mode, Data provider, Memory provider, and MCP configuration.",
        )
        def get_runtime_status() -> Dict[str, Any]:
            return client.call_tool("get_runtime_status", {})

        @tool(
            name="list_data_sources",
            description="List all structured tables (inbuilt + uploaded CSV) and indexed unstructured documents.",
        )
        def list_data_sources() -> Dict[str, Any]:
            return client.call_tool("list_data_sources", {})

        @tool(
            name="get_data_dictionary",
            description="Return auto-profiled column schemas, sample values, descriptions, and business aliases.",
        )
        def get_data_dictionary(table_name: str = "") -> Dict[str, Any]:
            return client.call_tool("get_data_dictionary", {"table_name": table_name})

        @tool(
            name="search_documents",
            description="Search indexed unstructured documents (PDF/DOCX/MD/TXT) and return cited excerpts.",
        )
        def search_documents(query: str, category: str = "", limit: int = 5) -> Dict[str, Any]:
            return client.call_tool("search_documents", {"query": query, "category": category, "limit": limit})

        return {
            "list_records": list_records,
            "get_record": get_record,
            "evaluate_domain_rules": evaluate_domain_rules,
            "query_domain_sql": query_domain_sql,
            "get_runtime_status": get_runtime_status,
            "list_data_sources": list_data_sources,
            "get_data_dictionary": get_data_dictionary,
            "search_documents": search_documents,
        }
