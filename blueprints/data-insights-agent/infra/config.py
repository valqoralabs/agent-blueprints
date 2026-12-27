"""Typed declarative configuration loader for `infra/config.yaml`."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


AGENT_ROOT = Path(__file__).resolve().parent.parent
VALID_MODES = frozenset({"read-only", "hitl-approval", "autonomous"})
VALID_PROVIDERS = frozenset({"inbuilt", "external"})
VALID_MCP_TRANSPORTS = frozenset({"inprocess", "stdio", "sse"})


@dataclass(frozen=True)
class AgentConfig:
    name: str = "Starter Agent"
    slug: str = "starter-agent"
    mode: str = "hitl-approval"
    model: str = "Qwen/Qwen3.8-27B"
    temperature: float = 0.2


@dataclass(frozen=True)
class DataConfig:
    provider: str = "inbuilt"
    engine: str = "sqlite"
    sqlite_path: str = "data/state.db"
    external_dsn_env: str = "VALQORA_CUSTOMER_DB_DSN"
    read_only_external: bool = True
    max_rows: int = 200


@dataclass(frozen=True)
class MemoryConfig:
    provider: str = "inbuilt"
    sqlite_path: str = "data/checkpoints.db"
    external_dsn_env: str = "VALQORA_AGENT_MEMORY_DSN"


@dataclass(frozen=True)
class MCPConfig:
    expose_server: bool = True
    transport: str = "inprocess"
    port: int = 9090
    servers_config: str = "mcp/servers.yaml"


@dataclass(frozen=True)
class SyncConfig:
    enabled: bool = False
    poll_interval_seconds: int = 30


@dataclass(frozen=True)
class RuntimeConfig:
    agent: AgentConfig = field(default_factory=AgentConfig)
    data: DataConfig = field(default_factory=DataConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    config_path: str = "infra/config.yaml"

    def resolve_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (AGENT_ROOT / p)


def _parse_bool(raw: Any, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    val = str(raw).strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _minimal_yaml_load(text: str) -> Dict[str, Any]:
    """Fallback two-level YAML parser when PyYAML is unavailable."""
    root: Dict[str, Any] = {}
    section: Optional[str] = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not raw_line.startswith(" ") and line.endswith(":"):
            section = line[:-1].strip()
            root[section] = {}
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            k = key.strip()
            v: Any = val.strip().strip('"').strip("'")
            if v.lower() in ("true", "false"):
                v = v.lower() == "true"
            elif v.isdigit():
                v = int(v)
            else:
                try:
                    v = float(v)
                except ValueError:
                    pass
            if section and raw_line.startswith(" "):
                root[section][k] = v
            else:
                root[k] = v
    return root


def _read_yaml_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if yaml is not None:
        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    return _minimal_yaml_load(text)


def load_config(config_path: Optional[str] = None) -> RuntimeConfig:
    """Load and validate runtime configuration from `infra/config.yaml` and env vars."""
    target = Path(config_path) if config_path else (AGENT_ROOT / "infra" / "config.yaml")
    if not target.is_absolute():
        target = AGENT_ROOT / target
    raw = _read_yaml_file(target)

    agent_raw = raw.get("agent") or {}
    data_raw = raw.get("data") or {}
    memory_raw = raw.get("memory") or {}
    mcp_raw = raw.get("mcp") or {}
    sync_raw = raw.get("sync") or {}

    mode = (os.getenv("VALQORA_AGENT_MODE") or str(agent_raw.get("mode", "hitl-approval"))).strip().lower()
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid agent.mode '{mode}'. Expected one of: {sorted(VALID_MODES)}")

    external_dsn_env = str(data_raw.get("external_dsn_env", "VALQORA_CUSTOMER_DB_DSN"))
    external_dsn_val = (os.getenv(external_dsn_env) or "").strip()
    explicit_engine = (os.getenv("VALQORA_DATA_ENGINE") or "").strip().lower()
    has_bq = bool((os.getenv("BIGQUERY_PROJECT_ID") or "").strip())
    has_sf = bool((os.getenv("SNOWFLAKE_ACCOUNT") or "").strip())
    explicit_provider = (os.getenv("VALQORA_DATA_PROVIDER") or "").strip().lower()
    if explicit_provider:
        data_provider = explicit_provider
    elif external_dsn_val or (explicit_engine and explicit_engine != "sqlite") or has_bq or has_sf:
        data_provider = "external"
    else:
        data_provider = str(data_raw.get("provider", "inbuilt")).strip().lower()
    if data_provider not in VALID_PROVIDERS:
        raise ValueError(f"Invalid data.provider '{data_provider}'. Expected one of: {sorted(VALID_PROVIDERS)}")

    if data_provider == "external":
        from infra.connectors.sql_engines import detect_external_sql_engine

        data_engine = detect_external_sql_engine(external_dsn_val, os.environ) or "postgresql"
    else:
        data_engine = "sqlite"

    memory_provider = (os.getenv("VALQORA_MEMORY_PROVIDER") or str(memory_raw.get("provider", "inbuilt"))).strip().lower()
    if memory_provider not in VALID_PROVIDERS:
        raise ValueError(f"Invalid memory.provider '{memory_provider}'. Expected one of: {sorted(VALID_PROVIDERS)}")

    mcp_transport = (os.getenv("VALQORA_MCP_TRANSPORT") or str(mcp_raw.get("transport", "inprocess"))).strip().lower()
    if mcp_transport not in VALID_MCP_TRANSPORTS:
        raise ValueError(f"Invalid mcp.transport '{mcp_transport}'. Expected one of: {sorted(VALID_MCP_TRANSPORTS)}")

    agent_cfg = AgentConfig(
        name=str(os.getenv("VALQORA_AGENT_DISPLAY_NAME") or agent_raw.get("name", "Starter Agent")),
        slug=str(os.getenv("VALQORA_AGENT_NAME") or agent_raw.get("slug", "starter-agent")),
        mode=mode,
        model=str(os.getenv("VALQORA_MODEL") or agent_raw.get("model", "Qwen/Qwen3.8-27B")),
        temperature=float(agent_raw.get("temperature", 0.2)),
    )
    data_cfg = DataConfig(
        provider=data_provider,
        engine=data_engine,
        sqlite_path=str(os.getenv("VALQORA_SQLITE_DB") or data_raw.get("sqlite_path", "data/state.db")),
        external_dsn_env=str(data_raw.get("external_dsn_env", "VALQORA_CUSTOMER_DB_DSN")),
        read_only_external=_parse_bool(data_raw.get("read_only_external"), True),
        max_rows=max(1, min(int(data_raw.get("max_rows", 200)), 500)),
    )
    memory_cfg = MemoryConfig(
        provider=memory_provider,
        sqlite_path=str(os.getenv("VALQORA_MEMORY_DB") or memory_raw.get("sqlite_path", "data/checkpoints.db")),
        external_dsn_env=str(memory_raw.get("external_dsn_env", "VALQORA_AGENT_MEMORY_DSN")),
    )
    mcp_cfg = MCPConfig(
        expose_server=_parse_bool(os.getenv("VALQORA_MCP_EXPOSE"), bool(mcp_raw.get("expose_server", True))),
        transport=mcp_transport,
        port=int(os.getenv("VALQORA_MCP_PORT") or mcp_raw.get("port", 9090)),
        servers_config=str(mcp_raw.get("servers_config", "mcp/servers.yaml")),
    )
    sync_cfg = SyncConfig(
        enabled=_parse_bool(os.getenv("VALQORA_SYNC_ENABLED"), bool(sync_raw.get("enabled", False))),
        poll_interval_seconds=max(5, int(sync_raw.get("poll_interval_seconds", 30))),
    )

    return RuntimeConfig(
        agent=agent_cfg,
        data=data_cfg,
        memory=memory_cfg,
        mcp=mcp_cfg,
        sync=sync_cfg,
        config_path=str(target),
    )
