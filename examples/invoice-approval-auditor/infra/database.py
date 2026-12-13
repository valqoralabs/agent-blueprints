"""Database adapter switching inbuilt SQLite WAL (`data/state.db`) <-> external Customer DB."""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from valqora.connectors import DBConnector
from infra.config import RuntimeConfig, load_config

MUTATION_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|RENAME|MERGE|EXEC|EXECUTE|COPY|LOCK|VACUUM|REINDEX|CALL|COMMENT|ATTACH|PRAGMA)\b",
    re.IGNORECASE,
)

DEFAULT_SEED_RECORDS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "INV-2026-8802",
        "title": "Northstar Advisory Partners (Missing PO)",
        "category": "Advisory",
        "owner": "ap-review@example.com",
        "metric_label": "Amount (USD)",
        "metric_value": 4200.0,
        "threshold": 2500.0,
        "status": "flagged",
        "severity": "critical",
        "summary": "Quarterly security assessment missing PO reference and exceeding $2,500 threshold.",
        "period": "2025-05",
    },
    {
        "id": "INV-2026-8803",
        "title": "Apex Logistics Group (PO-4418 Variance)",
        "category": "Logistics",
        "owner": "ap-review@example.com",
        "metric_label": "Amount (USD)",
        "metric_value": 2750.0,
        "threshold": 2500.0,
        "status": "flagged",
        "severity": "warning",
        "summary": "Freight surcharge pushed total above $2,500 finance sign-off threshold.",
        "period": "2025-05",
    },
    {
        "id": "INV-2026-8801",
        "title": "CloudScale Hosting Ltd (PO-4410)",
        "category": "Infrastructure",
        "owner": "cloud-finops@example.com",
        "metric_label": "Amount (USD)",
        "metric_value": 840.0,
        "threshold": 2500.0,
        "status": "approved",
        "severity": "ok",
        "summary": "Monthly compute reservation matched PO-4410 ($900 authorized) and cleared.",
        "period": "2025-06",
    },
    {
        "id": "INV-2026-8804",
        "title": "Meridian Security Labs (PO-4422)",
        "category": "Security",
        "owner": "sec-ops@example.com",
        "metric_label": "Amount (USD)",
        "metric_value": 1200.0,
        "threshold": 2500.0,
        "status": "open",
        "severity": "ok",
        "summary": "Annual certificate renewal within $2,500 auto-clear limit.",
        "period": "2025-06",
    },
)

DEFAULT_TREND_SERIES: Tuple[Dict[str, Any], ...] = (
    {"period": "2025-01", "compliance_pct": 97.2, "exceptions": 2},
    {"period": "2025-02", "compliance_pct": 96.5, "exceptions": 3},
    {"period": "2025-03", "compliance_pct": 95.8, "exceptions": 4},
    {"period": "2025-04", "compliance_pct": 94.1, "exceptions": 5},
    {"period": "2025-05", "compliance_pct": 89.4, "exceptions": 7},
    {"period": "2025-06", "compliance_pct": 93.6, "exceptions": 4},
)


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def validate_read_only_sql(query: str) -> None:
    """Fail-closed SQL validator permitting only read-only SELECT / WITH / EXPLAIN queries."""
    clean = (query or "").strip()
    if not clean:
        raise ValueError("SQL query cannot be empty.")

    stripped = re.sub(r"--[^\n]*", " ", clean)
    stripped = re.sub(r"/\*.*?\*/", " ", stripped, flags=re.DOTALL)
    stripped = re.sub(r"'(?:''|[^'])*'", "''", stripped)

    # Reject stacked multi-statements
    if ";" in stripped.rstrip(";"):
        raise PermissionError("Multiple SQL statements are not permitted in read-only query mode.")

    match = MUTATION_KEYWORDS.search(stripped)
    if match:
        raise PermissionError(
            f"[Read-Only SQL Guardrail] Destructive or mutating keyword '{match.group(0).upper()}' is blocked."
        )

    tokens = stripped.split()
    first = tokens[0].upper().rstrip(";") if tokens else ""
    if first not in ("SELECT", "WITH", "EXPLAIN"):
        raise PermissionError(f"[Read-Only SQL Guardrail] Only SELECT/WITH/EXPLAIN queries are allowed (got '{first}').")


class DatabaseAdapter:
    """Thread-safe adapter over inbuilt SQLite WAL or external read-only `DBConnector`."""

    def __init__(self, config: Optional[RuntimeConfig] = None) -> None:
        self.config = config or load_config()
        self.provider = self.config.data.provider
        self.sqlite_path = self.config.resolve_path(self.config.data.sqlite_path)
        self.max_rows = self.config.data.max_rows
        self._lock = threading.RLock()
        self._connector: Optional[DBConnector] = None
        self._initialized = False

        if self.provider == "external":
            dsn = (os.getenv(self.config.data.external_dsn_env) or "").strip()
            if not dsn:
                raise ValueError(
                    f"data.provider='external' requires environment variable '{self.config.data.external_dsn_env}'."
                )
            self._connector = DBConnector(dsn=dsn, lazy_connect=True, max_rows_default=self.max_rows)

        self._ensure_sqlite_schema()

    def _connect_sqlite(self) -> sqlite3.Connection:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.sqlite_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _ensure_sqlite_schema(self) -> None:
        with self._lock:
            if self._initialized:
                return
            with self._connect_sqlite() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS records (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        category TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        metric_label TEXT NOT NULL,
                        metric_value REAL NOT NULL,
                        threshold REAL NOT NULL,
                        status TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        period TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS trend_metrics (
                        period TEXT PRIMARY KEY,
                        compliance_pct REAL NOT NULL,
                        exceptions INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        action_id TEXT NOT NULL,
                        record_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        note TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS sync_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        sync_in_progress INTEGER NOT NULL DEFAULT 0,
                        state_version INTEGER NOT NULL DEFAULT 1,
                        cursor TEXT NOT NULL DEFAULT '',
                        last_synced_at TEXT NOT NULL DEFAULT '',
                        last_error TEXT NOT NULL DEFAULT ''
                    );
                    """
                )
                row_count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
                if row_count == 0 and self.provider == "inbuilt":
                    now = _utc_iso()
                    for rec in DEFAULT_SEED_RECORDS:
                        conn.execute(
                            """
                            INSERT INTO records (
                                id, title, category, owner, metric_label,
                                metric_value, threshold, status, severity, summary, period, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                rec["id"],
                                rec["title"],
                                rec["category"],
                                rec["owner"],
                                rec["metric_label"],
                                float(rec["metric_value"]),
                                float(rec["threshold"]),
                                rec["status"],
                                rec["severity"],
                                rec["summary"],
                                rec["period"],
                                now,
                            ),
                        )
                    for point in DEFAULT_TREND_SERIES:
                        conn.execute(
                            "INSERT OR IGNORE INTO trend_metrics (period, compliance_pct, exceptions) VALUES (?, ?, ?)",
                            (point["period"], float(point["compliance_pct"]), int(point["exceptions"])),
                        )
                    conn.execute(
                        """
                        INSERT INTO audit_log (action_id, record_id, action, actor, mode, status, note, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "ACT-SEED-001",
                            "INV-2026-8802",
                            "rule_flagged",
                            "system",
                            self.config.agent.mode,
                            "recorded",
                            "Initial audit sweep flagged INV-2026-8802 ($4,200.00 > $2,500.00 threshold, missing PO).",
                            now,
                        ),
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO sync_state (id, sync_in_progress, state_version, cursor, last_synced_at, last_error) VALUES (1, 0, 1, '', '', '')"
                )
                conn.commit()
            self._initialized = True

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Execute a validated read-only SQL query against the active provider."""
        validate_read_only_sql(query)
        limit = max(1, min(max_rows or self.max_rows, 500))

        if self.provider == "external" and self._connector is not None:
            return self._connector.execute_safe_query(query, params=params, max_rows=limit)

        t0 = time.perf_counter()
        with self._lock:
            with self._connect_sqlite() as conn:
                cur = conn.execute(query, params or ())
                rows = [dict(r) for r in cur.fetchmany(limit)]
        return {
            "status": "SUCCESS",
            "provider": "inbuilt",
            "rows_returned": len(rows),
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "row_limit_applied": limit,
            "data": rows,
            "safety": "READ_ONLY_VERIFIED",
        }

    def list_records(self, limit: int = 100) -> List[Dict[str, Any]]:
        if self.provider == "external" and self._connector is not None:
            res = self._connector.execute_safe_query("SELECT * FROM records ORDER BY id", max_rows=limit)
            return list(res.get("data", []))
        with self._lock:
            with self._connect_sqlite() as conn:
                cur = conn.execute("SELECT * FROM records ORDER BY id LIMIT ?", (int(limit),))
                return [dict(r) for r in cur.fetchall()]

    def get_record(self, record_id: str) -> Optional[Dict[str, Any]]:
        rid = (record_id or "").strip()
        if not rid:
            return None
        if self.provider == "external" and self._connector is not None:
            res = self._connector.execute_safe_query("SELECT * FROM records WHERE id = %s LIMIT 1", (rid,), max_rows=1)
            rows = res.get("data", [])
            return rows[0] if rows else None
        with self._lock:
            with self._connect_sqlite() as conn:
                row = conn.execute("SELECT * FROM records WHERE id = ? LIMIT 1", (rid,)).fetchone()
                return dict(row) if row else None

    def get_trend_series(self) -> List[Dict[str, Any]]:
        with self._lock:
            with self._connect_sqlite() as conn:
                cur = conn.execute("SELECT period, compliance_pct, exceptions FROM trend_metrics ORDER BY period")
                return [dict(r) for r in cur.fetchall()]

    def upsert_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        now = _utc_iso()
        with self._lock:
            with self._connect_sqlite() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO records (
                        id, title, category, owner, metric_label,
                        metric_value, threshold, status, severity, summary, period, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(record["id"]),
                        str(record["title"]),
                        str(record.get("category", "General")),
                        str(record.get("owner", "ops@example.com")),
                        str(record.get("metric_label", "Score")),
                        float(record.get("metric_value", 0.0)),
                        float(record.get("threshold", 1.0)),
                        str(record.get("status", "open")),
                        str(record.get("severity", "ok")),
                        str(record.get("summary", "")),
                        str(record.get("period", "2025-06")),
                        now,
                    ),
                )
                conn.commit()
        return self.get_record(str(record["id"])) or dict(record)

    def update_record_status(self, record_id: str, status: str) -> Optional[Dict[str, Any]]:
        now = _utc_iso()
        with self._lock:
            with self._connect_sqlite() as conn:
                conn.execute(
                    "UPDATE records SET status = ?, updated_at = ? WHERE id = ?",
                    (status, now, record_id),
                )
                conn.commit()
        return self.get_record(record_id)

    def append_audit_log(
        self,
        *,
        action_id: str,
        record_id: str,
        action: str,
        actor: str,
        mode: str,
        status: str,
        note: str,
    ) -> Dict[str, Any]:
        created_at = _utc_iso()
        with self._lock:
            with self._connect_sqlite() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO audit_log (action_id, record_id, action, actor, mode, status, note, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (action_id, record_id, action, actor, mode, status, note, created_at),
                )
                conn.commit()
                row_id = cur.lastrowid
        return {
            "id": row_id,
            "action_id": action_id,
            "record_id": record_id,
            "action": action,
            "actor": actor,
            "mode": mode,
            "status": status,
            "note": note,
            "created_at": created_at,
        }

    def get_audit_log(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            with self._connect_sqlite() as conn:
                cur = conn.execute(
                    "SELECT id, action_id, record_id, action, actor, mode, status, note, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                )
                return [dict(r) for r in cur.fetchall()]

    def get_sync_state(self) -> Dict[str, Any]:
        with self._lock:
            with self._connect_sqlite() as conn:
                row = conn.execute(
                    "SELECT sync_in_progress, state_version, cursor, last_synced_at, last_error FROM sync_state WHERE id = 1"
                ).fetchone()
                if not row:
                    return {
                        "sync_in_progress": False,
                        "state_version": 1,
                        "cursor": "",
                        "last_synced_at": "",
                        "last_error": "",
                    }
                return {
                    "sync_in_progress": bool(row["sync_in_progress"]),
                    "state_version": int(row["state_version"]),
                    "cursor": row["cursor"],
                    "last_synced_at": row["last_synced_at"],
                    "last_error": row["last_error"],
                }

    def update_sync_state(
        self,
        *,
        sync_in_progress: Optional[bool] = None,
        increment_version: bool = False,
        cursor: Optional[str] = None,
        last_synced_at: Optional[str] = None,
        last_error: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            current = self.get_sync_state()
            new_in_prog = current["sync_in_progress"] if sync_in_progress is None else bool(sync_in_progress)
            new_ver = current["state_version"] + (1 if increment_version else 0)
            new_cursor = current["cursor"] if cursor is None else cursor
            new_synced = current["last_synced_at"] if last_synced_at is None else last_synced_at
            new_err = current["last_error"] if last_error is None else last_error
            with self._connect_sqlite() as conn:
                conn.execute(
                    """
                    UPDATE sync_state
                    SET sync_in_progress = ?, state_version = ?, cursor = ?, last_synced_at = ?, last_error = ?
                    WHERE id = 1
                    """,
                    (1 if new_in_prog else 0, new_ver, new_cursor, new_synced, new_err),
                )
                conn.commit()
        return self.get_sync_state()

    def status_summary(self) -> Dict[str, Any]:
        if self.provider == "external":
            return {
                "provider": "external",
                "backend": "PostgreSQL (valqora.connectors.DBConnector)",
                "dsn_env": self.config.data.external_dsn_env,
                "read_only": self.config.data.read_only_external,
                "location": self.config.data.external_dsn_env,
            }
        return {
            "provider": "inbuilt",
            "backend": "SQLite WAL",
            "dsn_env": None,
            "read_only": False,
            "location": str(self.config.data.sqlite_path),
        }


_DB_LOCK = threading.Lock()
_DB_CACHE: Dict[str, DatabaseAdapter] = {}


def get_database(config: Optional[RuntimeConfig] = None) -> DatabaseAdapter:
    cfg = config or load_config()
    key = f"{cfg.data.provider}:{cfg.resolve_path(cfg.data.sqlite_path)}"
    with _DB_LOCK:
        if key not in _DB_CACHE:
            _DB_CACHE[key] = DatabaseAdapter(cfg)
        return _DB_CACHE[key]


def reset_database_cache() -> None:
    with _DB_LOCK:
        _DB_CACHE.clear()
