"""Optional single-flight `threading.Lock()` async delta sync helper."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional

from infra.database import DatabaseAdapter, get_database


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class DeltaSyncManager:
    """Single-flight non-blocking delta sync coordinator backed by SQLite WAL `sync_state`."""

    def __init__(self, db: Optional[DatabaseAdapter] = None) -> None:
        self.db = db or get_database()
        self._lock = threading.Lock()

    def _default_sync(self, cursor: str) -> Dict[str, Any]:
        return {
            "cursor": _utc_iso(),
            "records_synced": len(self.db.list_records()),
            "previous_cursor": cursor,
        }

    def run_once(self, sync_fn: Optional[Callable[[str], Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Execute one synchronous delta sync under the single-flight lock."""
        if not self._lock.acquire(blocking=False):
            return {"status": "ALREADY_RUNNING", "sync": self.db.get_sync_state()}
        try:
            current = self.db.get_sync_state()
            self.db.update_sync_state(sync_in_progress=True, last_error="")
            fn = sync_fn or self._default_sync
            result = fn(current.get("cursor", ""))
            new_cursor = str((result or {}).get("cursor") or _utc_iso())
            state = self.db.update_sync_state(
                sync_in_progress=False,
                increment_version=True,
                cursor=new_cursor,
                last_synced_at=_utc_iso(),
                last_error="",
            )
            return {"status": "SYNCED", "result": result, "sync": state}
        except Exception as exc:
            state = self.db.update_sync_state(
                sync_in_progress=False,
                last_error=str(exc),
            )
            return {"status": "ERROR", "error": str(exc), "sync": state}
        finally:
            self._lock.release()

    def trigger_async(self, sync_fn: Optional[Callable[[str], Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Start a background delta sync if one is not already running."""
        if not self._lock.acquire(blocking=False):
            return {"status": "ALREADY_RUNNING", "sync": self.db.get_sync_state()}

        current = self.db.get_sync_state()
        self.db.update_sync_state(sync_in_progress=True, last_error="")

        def _worker() -> None:
            try:
                fn = sync_fn or self._default_sync
                result = fn(current.get("cursor", ""))
                new_cursor = str((result or {}).get("cursor") or _utc_iso())
                self.db.update_sync_state(
                    sync_in_progress=False,
                    increment_version=True,
                    cursor=new_cursor,
                    last_synced_at=_utc_iso(),
                    last_error="",
                )
            except Exception as exc:
                self.db.update_sync_state(sync_in_progress=False, last_error=str(exc))
            finally:
                self._lock.release()

        thread = threading.Thread(target=_worker, name="valqora-delta-sync", daemon=True)
        thread.start()
        return {"status": "STARTED", "sync": self.db.get_sync_state()}


_SYNC_LOCK = threading.Lock()
_SYNC_MANAGER: Optional[DeltaSyncManager] = None


def get_sync_manager(db: Optional[DatabaseAdapter] = None) -> DeltaSyncManager:
    global _SYNC_MANAGER
    if db is not None:
        return DeltaSyncManager(db=db)
    with _SYNC_LOCK:
        if _SYNC_MANAGER is None:
            _SYNC_MANAGER = DeltaSyncManager()
        return _SYNC_MANAGER
