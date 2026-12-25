"""MCP client connecting Field Ticket Auditor runtime to `mcp/server.py` and `mcp/servers.yaml`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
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


def load_servers_registry(config: Optional[RuntimeConfig] = None) -> Dict[str, Any]:
    cfg = config or load_config()
    path = cfg.resolve_path(cfg.mcp.servers_config)
    if not path.exists():
        return {"inbuilt": {"name": "field-ticket-auditor-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}
    text = path.read_text(encoding="utf-8")
    if yaml is not None:
        parsed = yaml.safe_load(text)
        if isinstance(parsed, dict):
            return parsed
    return {"inbuilt": {"name": "field-ticket-auditor-mcp", "enabled": True, "transport": cfg.mcp.transport}, "external": []}


class MCPClient:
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
        with span(f"mcp.client.{name}", service="agent", kind="CLIENT", attributes={"mcp.tool.name": name, "mcp.transport": transport}):
            if transport == "stdio":
                return self._call_stdio(req)
            if transport == "sse" and os.getenv("VALQORA_MCP_REMOTE") == "1":
                inbuilt_url = str((self.registry.get("inbuilt") or {}).get("url") or f"http://127.0.0.1:{self.config.mcp.port}/mcp")
                return self._call_http(inbuilt_url, req)

            resp = dispatch_jsonrpc(req, db=self.db, config=self.config, memory=self.memory, transport="inprocess")
            return self._unwrap_rpc_response(resp)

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

    def _call_http(self, url: str, req: Dict[str, Any]) -> Dict[str, Any]:
        http_req = urllib.request.Request(
            url,
            data=json.dumps(req).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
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

        @tool(name="list_tickets", description="List audited field tickets optionally filtered by status or vendor.")
        def list_tickets(status: str = "", vendor_id: str = "", limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("list_tickets", {"status": status, "vendor_id": vendor_id, "limit": limit})

        @tool(name="get_ticket", description="Fetch one field ticket with line-by-line MSA audit findings and dollar receipts.")
        def get_ticket(ticket_id: str) -> Dict[str, Any]:
            return client.call_tool("get_ticket", {"ticket_id": ticket_id})

        @tool(name="audit_all_tickets", description="Run deterministic audit rules across all tickets, MSA schedules, and AFE caps.")
        def audit_all_tickets() -> Dict[str, Any]:
            return client.call_tool("audit_all_tickets", {})

        @tool(name="get_msa_rates", description="Fetch contracted Master Service Agreement (MSA) rates.")
        def get_msa_rates(vendor_id: str = "") -> Dict[str, Any]:
            return client.call_tool("get_msa_rates", {"vendor_id": vendor_id})

        @tool(name="get_afe_budgets", description="Fetch active AFE/PO budgets and utilization percentages.")
        def get_afe_budgets() -> Dict[str, Any]:
            return client.call_tool("get_afe_budgets", {})

        @tool(name="draft_dispute_letter", description="Draft a structured dispute letter or supervisor summary for a ticket.")
        def draft_dispute_letter(ticket_id: str, kind: str = "dispute") -> Dict[str, Any]:
            return client.call_tool("draft_dispute_letter", {"ticket_id": ticket_id, "kind": kind})

        @tool(name="query_domain_sql", description="Execute a read-only SQL SELECT/WITH/EXPLAIN query against the audit database.")
        def query_domain_sql(sql: str, limit: int = 50) -> Dict[str, Any]:
            return client.call_tool("query_domain_sql", {"sql": sql, "limit": limit})

        @tool(name="get_runtime_status", description="Inspect runtime mode, Data/Memory providers, and MCP status.")
        def get_runtime_status() -> Dict[str, Any]:
            return client.call_tool("get_runtime_status", {})

        return {
            "list_tickets": list_tickets,
            "get_ticket": get_ticket,
            "audit_all_tickets": audit_all_tickets,
            "get_msa_rates": get_msa_rates,
            "get_afe_budgets": get_afe_budgets,
            "draft_dispute_letter": draft_dispute_letter,
            "query_domain_sql": query_domain_sql,
            "get_runtime_status": get_runtime_status,
        }
