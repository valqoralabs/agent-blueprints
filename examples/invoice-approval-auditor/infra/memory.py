"""Memory adapter switching inbuilt SQLite WAL (`data/checkpoints.db`) <-> external Postgres."""

from __future__ import annotations

import os
import threading
from typing import Any, Dict, List, Optional

from valqora.memory import AgentCheckpointer
from infra.config import RuntimeConfig, load_config


class MemoryAdapter:
    """Thread-safe checkpoint memory adapter over `valqora.memory.AgentCheckpointer`."""

    def __init__(self, config: Optional[RuntimeConfig] = None) -> None:
        self.config = config or load_config()
        self.provider = self.config.memory.provider
        self.sqlite_path = str(self.config.resolve_path(self.config.memory.sqlite_path))
        self.postgres_dsn = ""

        if self.provider == "external":
            dsn = (os.getenv(self.config.memory.external_dsn_env) or "").strip()
            if not dsn:
                raise ValueError(
                    f"memory.provider='external' requires environment variable '{self.config.memory.external_dsn_env}'."
                )
            self.postgres_dsn = dsn
            self.checkpointer = AgentCheckpointer(db_path=self.sqlite_path, postgres_dsn=dsn)
        else:
            # Force SQLite WAL even if ambient Postgres env vars exist in the shell.
            self.checkpointer = AgentCheckpointer(db_path=self.sqlite_path, postgres_dsn="")
            self.checkpointer._use_postgres = False
            self.checkpointer.postgres_dsn = ""

    def recall(self, task_id: str, state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        tid = ""
        if isinstance(state, dict):
            tid = str(state.get("thread_id") or "").strip()
        tid = tid or (task_id or "").strip()
        if not tid:
            return {"status": "empty", "messages": [], "step": 0}
        ckpt = self.checkpointer.get_tuple(tid)
        if not ckpt:
            return {"status": "new_thread", "thread_id": tid, "messages": [], "step": 0}
        return {
            "status": "recalled",
            "thread_id": tid,
            "checkpoint_id": ckpt["checkpoint_id"],
            "step": ckpt["step"],
            "messages": ckpt.get("messages", []),
        }

    def save(
        self,
        thread_id: str,
        state: Dict[str, Any],
        messages: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.checkpointer.put(
            thread_id=thread_id,
            state=state,
            messages=messages,
            metadata=metadata,
        )

    def list_threads(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.checkpointer.list_threads(limit=limit)

    def get_thread_history(self, thread_id: str, limit: int = 20) -> Dict[str, Any]:
        return {
            "thread_id": thread_id,
            "latest": self.checkpointer.get_tuple(thread_id),
            "checkpoints": self.checkpointer.list_checkpoints(thread_id, limit=limit),
        }

    def status_summary(self) -> Dict[str, Any]:
        threads = self.list_threads(limit=50)
        if self.provider == "external":
            return {
                "provider": "external",
                "backend": "PostgreSQL (AgentCheckpointer)",
                "dsn_env": self.config.memory.external_dsn_env,
                "location": self.config.memory.external_dsn_env,
                "thread_count": len(threads),
            }
        return {
            "provider": "inbuilt",
            "backend": "SQLite WAL (AgentCheckpointer)",
            "dsn_env": None,
            "location": str(self.config.memory.sqlite_path),
            "thread_count": len(threads),
        }


_MEM_LOCK = threading.Lock()
_MEM_CACHE: Dict[str, MemoryAdapter] = {}


def get_memory(config: Optional[RuntimeConfig] = None) -> MemoryAdapter:
    cfg = config or load_config()
    key = f"{cfg.memory.provider}:{cfg.resolve_path(cfg.memory.sqlite_path)}"
    with _MEM_LOCK:
        if key not in _MEM_CACHE:
            _MEM_CACHE[key] = MemoryAdapter(cfg)
        return _MEM_CACHE[key]


def reset_memory_cache() -> None:
    with _MEM_LOCK:
        _MEM_CACHE.clear()
