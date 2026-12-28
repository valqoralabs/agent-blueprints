"""Server-enforced per-user isolated thread persistence & smart auto-titling."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from infra.config import RuntimeConfig, load_config

MAX_TITLE_LEN = 40
MAX_CUSTOM_TITLE_LEN = 80

_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|yo|sup|good\s+(?:morning|afternoon|evening|day)|howdy|thanks|thank\s+you|ok|okay|test|ping)[\s!.,?]*$",
    re.IGNORECASE,
)
_LEAD_IN_RE = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+|will\s+you\s+|i\s+want\s+(?:to\s+see\s+|you\s+to\s+)?)?"
    r"(?:show\s+me\s+|show\s+|tell\s+me\s+about\s+|tell\s+me\s+|give\s+me\s+|"
    r"what\s+is\s+the\s+|what's\s+the\s+|whats\s+the\s+|what\s+are\s+the\s+|what\s+is\s+|what's\s+|whats\s+|"
    r"list\s+all\s+|list\s+the\s+|list\s+|find\s+me\s+|find\s+the\s+|find\s+|flag\s+|check\s+|get\s+me\s+|get\s+the\s+|get\s+)?",
    re.IGNORECASE,
)


class AccessDeniedError(PermissionError):
    """HTTP 403 error raised on cross-user thread access or viewer-role mutation attempts."""

    status_code = 403

    def __init__(self, message: str = "Access denied.") -> None:
        super().__init__(message)
        self.detail = message


class ThreadNotFoundError(LookupError):
    """HTTP 404 error raised when a requested thread ID does not exist."""

    status_code = 404

    def __init__(self, message: str = "Thread not found.") -> None:
        super().__init__(message)
        self.detail = message


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _normalize_email(raw: str) -> str:
    return (raw or "").strip().lower()


def summarize_thread_title(prompts: Sequence[str], *, max_len: int = MAX_TITLE_LEN) -> str:
    """Deterministically build a short, readable thread title from the first few prompts."""
    cleaned_prompts = [re.sub(r"\s+", " ", str(p or "").strip()) for p in prompts if str(p or "").strip()]
    if not cleaned_prompts:
        return "New thread"

    candidate = ""
    for p in cleaned_prompts:
        if not _GREETING_RE.match(p):
            candidate = p
            break
    if not candidate:
        return "New conversation"

    # Strip conversational lead-in once
    stripped = _LEAD_IN_RE.sub("", candidate, count=1).strip()
    if len(stripped) >= 4:
        candidate = stripped

    candidate = candidate.rstrip("?.!,;: ").strip()
    if not candidate:
        return "New conversation"

    # Capitalize first letter without flattening acronyms like NIP, POS, HMO
    candidate = candidate[0].upper() + candidate[1:]

    if len(candidate) <= max_len:
        return candidate

    # Trim cleanly on a word boundary
    cut = candidate[: max_len + 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    else:
        cut = candidate[:max_len]
    return cut.rstrip(" ,;:-") + "…"


class UserThreadStore:
    """Thread-safe per-user isolated conversation store (SQLite WAL by default, Postgres when configured)."""

    def __init__(self, config: Optional[RuntimeConfig] = None) -> None:
        self.config = config or load_config()
        self.sqlite_path = self.config.resolve_path(self.config.memory.sqlite_path)
        self._lock = threading.RLock()
        self._use_postgres = False
        self._postgres_dsn = ""

        if self.config.memory.provider == "external":
            dsn = (os.getenv(self.config.memory.external_dsn_env) or "").strip()
            if dsn:
                self._postgres_dsn = dsn
                self._use_postgres = True

        self._ensure_schema()

    def _connect_sqlite(self) -> sqlite3.Connection:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.sqlite_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _connect_pg(self) -> Any:
        import psycopg2  # type: ignore
        import psycopg2.extras  # type: ignore

        return psycopg2.connect(self._postgres_dsn, cursor_factory=psycopg2.extras.RealDictCursor)

    def _ensure_schema(self) -> None:
        with self._lock:
            if self._use_postgres:
                with self._connect_pg() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS valqora_user_threads (
                                thread_id TEXT PRIMARY KEY,
                                owner_email TEXT NOT NULL,
                                title TEXT NOT NULL,
                                title_custom INTEGER NOT NULL DEFAULT 0,
                                turn_count INTEGER NOT NULL DEFAULT 0,
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL
                            );
                            CREATE TABLE IF NOT EXISTS valqora_user_thread_messages (
                                id TEXT PRIMARY KEY,
                                thread_id TEXT NOT NULL REFERENCES valqora_user_threads(thread_id) ON DELETE CASCADE,
                                seq INTEGER NOT NULL,
                                role TEXT NOT NULL,
                                content TEXT NOT NULL,
                                artifacts_json TEXT NOT NULL DEFAULT '{}',
                                tool_trace_json TEXT NOT NULL DEFAULT '[]',
                                created_at TEXT NOT NULL
                            );
                            CREATE INDEX IF NOT EXISTS idx_vut_owner_updated
                                ON valqora_user_threads (owner_email, updated_at DESC);
                            CREATE INDEX IF NOT EXISTS idx_vutm_thread_seq
                                ON valqora_user_thread_messages (thread_id, seq ASC);
                            """
                        )
                    conn.commit()
                return

            with self._connect_sqlite() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS valqora_user_threads (
                        thread_id TEXT PRIMARY KEY,
                        owner_email TEXT NOT NULL,
                        title TEXT NOT NULL,
                        title_custom INTEGER NOT NULL DEFAULT 0,
                        turn_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS valqora_user_thread_messages (
                        id TEXT PRIMARY KEY,
                        thread_id TEXT NOT NULL,
                        seq INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        artifacts_json TEXT NOT NULL DEFAULT '{}',
                        tool_trace_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (thread_id) REFERENCES valqora_user_threads(thread_id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_vut_owner_updated
                        ON valqora_user_threads (owner_email, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_vutm_thread_seq
                        ON valqora_user_thread_messages (thread_id, seq ASC);
                    """
                )
                conn.commit()

    def _ph(self) -> str:
        return "%s" if self._use_postgres else "?"

    def _fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        if self._use_postgres:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, tuple(params))
                    return [dict(r) for r in cur.fetchall()]
        with self._connect_sqlite() as conn:
            return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]

    def _fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        rows = self._fetchall(sql, params)
        return rows[0] if rows else None

    def _exec(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
        if self._use_postgres:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    for sql, params in statements:
                        cur.execute(sql, tuple(params))
                conn.commit()
            return
        with self._connect_sqlite() as conn:
            for sql, params in statements:
                conn.execute(sql, tuple(params))
            conn.commit()

    @staticmethod
    def _thread_dict(row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "thread_id": str(row["thread_id"]),
            "owner_email": str(row["owner_email"]),
            "title": str(row["title"]),
            "title_custom": bool(int(row.get("title_custom") or 0)),
            "turn_count": int(row.get("turn_count") or 0),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def list_threads(self, owner_email: str, *, limit: int = 40) -> List[Dict[str, Any]]:
        owner = _normalize_email(owner_email)
        if not owner:
            raise AccessDeniedError("Authenticated user email is required.")
        p = self._ph()
        rows = self._fetchall(
            f"""
            SELECT thread_id, owner_email, title, title_custom, turn_count, created_at, updated_at
            FROM valqora_user_threads
            WHERE owner_email = {p}
            ORDER BY updated_at DESC
            LIMIT {p}
            """,
            (owner, max(1, min(int(limit or 40), 100))),
        )
        return [self._thread_dict(r) for r in rows]

    def ensure_thread_ownership(self, owner_email: str, thread_id: str) -> Optional[Dict[str, Any]]:
        owner = _normalize_email(owner_email)
        tid = (thread_id or "").strip()
        if not owner:
            raise AccessDeniedError("Authenticated user email is required.")
        if not tid:
            return None
        p = self._ph()
        row = self._fetchone(
            f"SELECT thread_id, owner_email, title, title_custom, turn_count, created_at, updated_at FROM valqora_user_threads WHERE thread_id = {p}",
            (tid,),
        )
        if row is None:
            return None
        if _normalize_email(row["owner_email"]) != owner:
            raise AccessDeniedError("You do not have access to this thread.")
        return self._thread_dict(row)

    def get_thread(self, owner_email: str, thread_id: str) -> Dict[str, Any]:
        owner = _normalize_email(owner_email)
        tid = (thread_id or "").strip()
        if not tid:
            raise ValueError("Field 'thread_id' is required.")
        with self._lock:
            existing = self.ensure_thread_ownership(owner, tid)
            if existing is None:
                raise ThreadNotFoundError("Thread not found.")
            p = self._ph()
            msg_rows = self._fetchall(
                f"""
                SELECT id, seq, role, content, artifacts_json, tool_trace_json, created_at
                FROM valqora_user_thread_messages
                WHERE thread_id = {p}
                ORDER BY seq ASC
                """,
                (tid,),
            )
        messages: List[Dict[str, Any]] = []
        for mr in msg_rows:
            try:
                artifacts = json.loads(mr.get("artifacts_json") or "{}")
            except Exception:
                artifacts = {}
            try:
                tool_trace = json.loads(mr.get("tool_trace_json") or "[]")
            except Exception:
                tool_trace = []
            entry: Dict[str, Any] = {
                "id": str(mr["id"]),
                "role": str(mr["role"]),
                "content": str(mr["content"]),
                "created_at": str(mr["created_at"]),
            }
            if mr["role"] == "assistant":
                entry["artifacts"] = artifacts if isinstance(artifacts, dict) else {}
                entry["tool_trace"] = tool_trace if isinstance(tool_trace, list) else []
            messages.append(entry)
        return {"thread": existing, "messages": messages}

    def record_turn(
        self,
        owner_email: str,
        thread_id: str,
        prompt: str,
        response: str,
        *,
        artifacts: Optional[Dict[str, Any]] = None,
        tool_trace: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        owner = _normalize_email(owner_email)
        tid = (thread_id or "").strip()
        if not owner:
            raise AccessDeniedError("Authenticated user email is required.")
        if not tid:
            raise ValueError("Field 'thread_id' is required.")
        now = _utc_iso()
        p = self._ph()

        with self._lock:
            existing = self.ensure_thread_ownership(owner, tid)
            stmts: List[tuple[str, Sequence[Any]]] = []
            if existing is None:
                title = summarize_thread_title([prompt])
                stmts.append(
                    (
                        f"""
                        INSERT INTO valqora_user_threads
                            (thread_id, owner_email, title, title_custom, turn_count, created_at, updated_at)
                        VALUES ({p}, {p}, {p}, 0, 1, {p}, {p})
                        """,
                        (tid, owner, title, now, now),
                    )
                )
                next_seq = 1
                new_turn_count = 1
                new_title = title
                title_custom = False
            else:
                seq_row = self._fetchone(
                    f"SELECT COALESCE(MAX(seq), 0) AS max_seq FROM valqora_user_thread_messages WHERE thread_id = {p}",
                    (tid,),
                )
                next_seq = int((seq_row or {}).get("max_seq") or 0) + 1
                new_turn_count = existing["turn_count"] + 1
                title_custom = existing["title_custom"]
                new_title = existing["title"]
                if not title_custom and new_turn_count <= 3:
                    prior_user_rows = self._fetchall(
                        f"SELECT content FROM valqora_user_thread_messages WHERE thread_id = {p} AND role = 'user' ORDER BY seq ASC",
                        (tid,),
                    )
                    all_prompts = [str(r["content"]) for r in prior_user_rows] + [prompt]
                    new_title = summarize_thread_title(all_prompts)
                stmts.append(
                    (
                        f"""
                        UPDATE valqora_user_threads
                        SET title = {p}, turn_count = {p}, updated_at = {p}
                        WHERE thread_id = {p} AND owner_email = {p}
                        """,
                        (new_title, new_turn_count, now, tid, owner),
                    )
                )

            u_id = f"u-{uuid.uuid4().hex[:12]}"
            a_id = f"a-{uuid.uuid4().hex[:12]}"
            stmts.append(
                (
                    f"""
                    INSERT INTO valqora_user_thread_messages
                        (id, thread_id, seq, role, content, artifacts_json, tool_trace_json, created_at)
                    VALUES ({p}, {p}, {p}, 'user', {p}, '{{}}', '[]', {p})
                    """,
                    (u_id, tid, next_seq, prompt, now),
                )
            )
            stmts.append(
                (
                    f"""
                    INSERT INTO valqora_user_thread_messages
                        (id, thread_id, seq, role, content, artifacts_json, tool_trace_json, created_at)
                    VALUES ({p}, {p}, {p}, 'assistant', {p}, {p}, {p}, {p})
                    """,
                    (
                        a_id,
                        tid,
                        next_seq + 1,
                        response,
                        json.dumps(artifacts or {}, default=str),
                        json.dumps(tool_trace or [], default=str),
                        now,
                    ),
                )
            )
            self._exec(stmts)
            return {
                "thread_id": tid,
                "owner_email": owner,
                "title": new_title,
                "title_custom": title_custom,
                "turn_count": new_turn_count,
                "created_at": existing["created_at"] if existing else now,
                "updated_at": now,
                "user_message_id": u_id,
                "assistant_message_id": a_id,
            }

    def rename_thread(self, owner_email: str, thread_id: str, title: str) -> Dict[str, Any]:
        owner = _normalize_email(owner_email)
        tid = (thread_id or "").strip()
        clean_title = re.sub(r"\s+", " ", str(title or "").strip())
        if not tid:
            raise ValueError("Field 'thread_id' is required.")
        if not clean_title:
            raise ValueError("Thread title cannot be empty.")
        clean_title = clean_title[:MAX_CUSTOM_TITLE_LEN]
        now = _utc_iso()
        p = self._ph()

        with self._lock:
            existing = self.ensure_thread_ownership(owner, tid)
            if existing is None:
                raise ThreadNotFoundError("Thread not found.")
            self._exec(
                [
                    (
                        f"""
                        UPDATE valqora_user_threads
                        SET title = {p}, title_custom = 1, updated_at = {p}
                        WHERE thread_id = {p} AND owner_email = {p}
                        """,
                        (clean_title, now, tid, owner),
                    )
                ]
            )
            return {
                **existing,
                "title": clean_title,
                "title_custom": True,
                "updated_at": now,
            }

    def delete_thread(self, owner_email: str, thread_id: str) -> None:
        owner = _normalize_email(owner_email)
        tid = (thread_id or "").strip()
        if not tid:
            raise ValueError("Field 'thread_id' is required.")
        p = self._ph()
        with self._lock:
            existing = self.ensure_thread_ownership(owner, tid)
            if existing is None:
                raise ThreadNotFoundError("Thread not found.")
            self._exec(
                [
                    (f"DELETE FROM valqora_user_thread_messages WHERE thread_id = {p}", (tid,)),
                    (f"DELETE FROM valqora_user_threads WHERE thread_id = {p} AND owner_email = {p}", (tid, owner)),
                ]
            )


_THREADS_LOCK = threading.Lock()
_THREADS_CACHE: Dict[str, UserThreadStore] = {}


def get_user_threads(config: Optional[RuntimeConfig] = None) -> UserThreadStore:
    cfg = config or load_config()
    key = f"{cfg.memory.provider}:{cfg.resolve_path(cfg.memory.sqlite_path)}"
    with _THREADS_LOCK:
        if key not in _THREADS_CACHE:
            _THREADS_CACHE[key] = UserThreadStore(cfg)
        return _THREADS_CACHE[key]


def reset_user_threads_cache() -> None:
    with _THREADS_LOCK:
        _THREADS_CACHE.clear()
