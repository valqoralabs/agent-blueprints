"""Unit tests for server-enforced per-user isolated thread persistence & auto-titling."""

from __future__ import annotations

from pathlib import Path

import pytest

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig
from infra.user_threads import AccessDeniedError, ThreadNotFoundError, UserThreadStore, summarize_thread_title


def _make_store(tmp_path: Path) -> UserThreadStore:
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    return UserThreadStore(cfg)


def test_summarize_thread_title_skips_greetings_and_trims_cleanly() -> None:
    assert summarize_thread_title([]) == "New thread"
    assert summarize_thread_title(["hello"]) == "New conversation"
    assert summarize_thread_title(["Hi!", "good morning"]) == "New conversation"
    assert (
        summarize_thread_title(["hello", "What is the most recent NIP or POS transaction?"])
        == "Most recent NIP or POS transaction"
    )
    long_title = summarize_thread_title(
        ["Can you please show me all unreconciled settlement transactions exceeding SLA deadlines across every switch rail?"]
    )
    assert long_title.endswith("…")
    assert len(long_title) <= 41


def test_two_user_thread_isolation_and_rename_lock(tmp_path: Path) -> None:
    store = _make_store(tmp_path)

    # Turn 1 greeting -> Turn 2 substantive auto-upgrades title
    t1 = store.record_turn("alice@example.com", "thr-alice-1", "hello", "Hi! How can I help?")
    assert t1["title"] == "New conversation"
    assert t1["turn_count"] == 1

    t2 = store.record_turn(
        "alice@example.com",
        "thr-alice-1",
        "What is the most recent NIP or POS transaction?",
        "Latest is SIM-TX-1.",
        artifacts={"sql_queries": ["SELECT 1"]},
        tool_trace=[{"step": 1, "tool": "query_domain_sql", "arguments": {}, "duration_ms": 3, "status": "OK", "summary": "1 row"}],
    )
    assert t2["title"] == "Most recent NIP or POS transaction"
    assert t2["turn_count"] == 2

    # Bob cannot see Alice's thread or mutate it
    assert store.list_threads("bob@example.com") == []
    with pytest.raises(AccessDeniedError):
        store.get_thread("bob@example.com", "thr-alice-1")
    with pytest.raises(AccessDeniedError):
        store.record_turn("bob@example.com", "thr-alice-1", "hijack", "nope")
    with pytest.raises(AccessDeniedError):
        store.rename_thread("bob@example.com", "thr-alice-1", "Bob's title")
    with pytest.raises(AccessDeniedError):
        store.delete_thread("bob@example.com", "thr-alice-1")

    # Alice renames manually -> locked against subsequent auto-title update
    renamed = store.rename_thread("alice@example.com", "thr-alice-1", "Morning NIP check")
    assert renamed["title"] == "Morning NIP check"
    assert renamed["title_custom"] is True

    t3 = store.record_turn("alice@example.com", "thr-alice-1", "Show top 5 switches", "Done.")
    assert t3["title"] == "Morning NIP check"
    assert t3["turn_count"] == 3

    # Detail preserves artifacts & tool_trace
    detail = store.get_thread("alice@example.com", "thr-alice-1")
    assert len(detail["messages"]) == 6
    assert detail["messages"][3]["artifacts"]["sql_queries"] == ["SELECT 1"]
    assert detail["messages"][3]["tool_trace"][0]["tool"] == "query_domain_sql"

    # Alice deletes cleanly -> 404 thereafter
    store.delete_thread("alice@example.com", "thr-alice-1")
    assert store.list_threads("alice@example.com") == []
    with pytest.raises(ThreadNotFoundError):
        store.get_thread("alice@example.com", "thr-alice-1")
