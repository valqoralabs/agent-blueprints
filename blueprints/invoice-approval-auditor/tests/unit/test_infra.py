"""Unit tests for config, SQLite WAL database, thread-scoped memory, and single-flight sync."""

from pathlib import Path

import pytest

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig, load_config
from infra.database import DatabaseAdapter, validate_read_only_sql
from infra.memory import MemoryAdapter
from infra.sync import DeltaSyncManager


def _cfg(tmp_path: Path, data_provider: str = "inbuilt", memory_provider: str = "inbuilt") -> RuntimeConfig:
    return RuntimeConfig(
        agent=AgentConfig(name="Test Agent", slug="test-agent", mode="hitl-approval"),
        data=DataConfig(provider=data_provider, sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider=memory_provider, sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )


def test_load_config_defaults_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config()
    assert cfg.agent.mode in ("read-only", "hitl-approval", "autonomous")
    assert cfg.data.provider == "inbuilt"
    assert cfg.memory.provider == "inbuilt"
    assert cfg.mcp.expose_server is True

    monkeypatch.setenv("VALQORA_AGENT_MODE", "invalid-mode")
    with pytest.raises(ValueError):
        load_config()


def test_database_sqlite_wal_and_read_only_sql_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DatabaseAdapter(_cfg(tmp_path))
    res = db.execute_safe_query("SELECT id, status FROM records ORDER BY id")
    assert res["status"] == "SUCCESS"
    assert res["rows_returned"] == 10

    with pytest.raises(PermissionError):
        validate_read_only_sql("DELETE FROM records")

    with pytest.raises(PermissionError):
        validate_read_only_sql("SELECT 1; DROP TABLE records")

    monkeypatch.delenv("VALQORA_CUSTOMER_DB_DSN", raising=False)
    with pytest.raises(ValueError):
        DatabaseAdapter(_cfg(tmp_path, data_provider="external"))


def test_memory_thread_isolation_and_external_dsn_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mem = MemoryAdapter(_cfg(tmp_path))
    mem.save("thread-a", {"user_prompt": "hi A"}, messages=[{"role": "user", "content": "hi A"}])
    mem.save("thread-b", {"user_prompt": "hi B"}, messages=[{"role": "user", "content": "hi B"}])

    hist_a = mem.get_thread_history("thread-a")
    hist_b = mem.get_thread_history("thread-b")
    assert hist_a["latest"]["messages"][0]["content"] == "hi A"
    assert hist_b["latest"]["messages"][0]["content"] == "hi B"
    assert len(mem.list_threads()) == 2

    monkeypatch.delenv("VALQORA_AGENT_MEMORY_DSN", raising=False)
    with pytest.raises(ValueError):
        MemoryAdapter(_cfg(tmp_path, memory_provider="external"))


def test_delta_sync_single_flight_increments_version(tmp_path: Path) -> None:
    db = DatabaseAdapter(_cfg(tmp_path))
    mgr = DeltaSyncManager(db=db)
    v0 = db.get_sync_state()["state_version"]
    res = mgr.run_once(lambda cur: {"cursor": "cursor-2", "prev": cur})
    assert res["status"] == "SYNCED"
    assert res["sync"]["state_version"] == v0 + 1
    assert res["sync"]["cursor"] == "cursor-2"
