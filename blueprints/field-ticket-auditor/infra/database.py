"""Durable SQLite WAL persistence for MSA rates, AFE/PO budgets, field tickets, drafts, and immutable audit trail."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from valqora.connectors import DBConnector

from infra.config import AGENT_ROOT, RuntimeConfig, load_config

MUTATION_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|RENAME|MERGE|EXEC|EXECUTE|COPY|LOCK|VACUUM|REINDEX|CALL|COMMENT|ATTACH|PRAGMA)\b",
    re.IGNORECASE,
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


def _load_json_file(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


class DatabaseAdapter:
    """Thread-safe adapter over inbuilt SQLite WAL (`STATE_DB_PATH` / `data/state.db`) or external `DBConnector`."""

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
                    CREATE TABLE IF NOT EXISTS msa_rates (
                        vendor_id TEXT NOT NULL,
                        vendor_name TEXT NOT NULL,
                        msa_number TEXT NOT NULL,
                        effective_from TEXT NOT NULL,
                        effective_to TEXT NOT NULL,
                        rate_code TEXT NOT NULL,
                        description TEXT NOT NULL,
                        category TEXT NOT NULL,
                        unit TEXT NOT NULL,
                        contract_rate_usd REAL NOT NULL,
                        max_ot_multiplier REAL NOT NULL DEFAULT 1.0,
                        flat_cap_usd REAL,
                        clause_ref TEXT NOT NULL,
                        PRIMARY KEY (vendor_id, rate_code)
                    );

                    CREATE TABLE IF NOT EXISTS afe_budgets (
                        afe_id TEXT PRIMARY KEY,
                        po_number TEXT NOT NULL,
                        well_name TEXT NOT NULL,
                        district TEXT NOT NULL,
                        description TEXT NOT NULL,
                        budget_cap_usd REAL NOT NULL,
                        prior_committed_usd REAL NOT NULL,
                        warning_threshold_pct REAL NOT NULL DEFAULT 85.0,
                        approver_role TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS field_tickets (
                        ticket_id TEXT PRIMARY KEY,
                        vendor_id TEXT NOT NULL,
                        vendor_name TEXT NOT NULL,
                        msa_number TEXT NOT NULL,
                        afe_id TEXT NOT NULL,
                        po_number TEXT NOT NULL,
                        well_name TEXT NOT NULL,
                        service_date TEXT NOT NULL,
                        submitted_at TEXT NOT NULL,
                        field_signer TEXT NOT NULL,
                        work_summary TEXT NOT NULL,
                        workflow_status TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY (afe_id) REFERENCES afe_budgets(afe_id)
                    );

                    CREATE TABLE IF NOT EXISTS ticket_line_items (
                        ticket_id TEXT NOT NULL,
                        line_no INTEGER NOT NULL,
                        rate_code TEXT NOT NULL,
                        description TEXT NOT NULL,
                        qty REAL NOT NULL,
                        unit TEXT NOT NULL,
                        multiplier REAL NOT NULL DEFAULT 1.0,
                        billed_rate_usd REAL NOT NULL,
                        ot_preapproved INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (ticket_id, line_no),
                        FOREIGN KEY (ticket_id) REFERENCES field_tickets(ticket_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS audit_trail (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        action_id TEXT NOT NULL,
                        ticket_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        previous_status TEXT NOT NULL,
                        new_status TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        variance_usd REAL NOT NULL DEFAULT 0.0,
                        note TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS dispute_drafts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticket_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        provenance TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        body TEXT NOT NULL,
                        created_by TEXT NOT NULL,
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
                row = conn.execute("SELECT id FROM sync_state WHERE id = 1").fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO sync_state (id, sync_in_progress, state_version, cursor, last_synced_at, last_error) VALUES (1, 0, 1, '', ?, '')",
                        (_utc_iso(),),
                    )
                self._seed_if_empty(conn)
                conn.commit()
            self._initialized = True

    def _seed_if_empty(self, conn: sqlite3.Connection) -> None:
        data_dir = AGENT_ROOT / "data"

        if conn.execute("SELECT COUNT(*) FROM msa_rates").fetchone()[0] == 0:
            msa_path = data_dir / "msa_rate_sheet.json"
            if msa_path.exists():
                payload = _load_json_file(msa_path)
                for vendor in payload.get("vendors", []):
                    for rate in vendor.get("rates", []):
                        conn.execute(
                            """
                            INSERT INTO msa_rates (
                                vendor_id, vendor_name, msa_number, effective_from, effective_to,
                                rate_code, description, category, unit, contract_rate_usd,
                                max_ot_multiplier, flat_cap_usd, clause_ref
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                vendor["vendor_id"],
                                vendor["vendor_name"],
                                vendor["msa_number"],
                                vendor["effective_from"],
                                vendor["effective_to"],
                                rate["rate_code"],
                                rate["description"],
                                rate["category"],
                                rate["unit"],
                                float(rate["contract_rate_usd"]),
                                float(rate.get("max_ot_multiplier", 1.0)),
                                float(rate["flat_cap_usd"]) if rate.get("flat_cap_usd") is not None else None,
                                rate["clause_ref"],
                            ),
                        )

        if conn.execute("SELECT COUNT(*) FROM afe_budgets").fetchone()[0] == 0:
            afe_path = data_dir / "afe_budgets.json"
            if afe_path.exists():
                payload = _load_json_file(afe_path)
                for b in payload.get("budgets", []):
                    conn.execute(
                        """
                        INSERT INTO afe_budgets (
                            afe_id, po_number, well_name, district, description,
                            budget_cap_usd, prior_committed_usd, warning_threshold_pct, approver_role
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            b["afe_id"],
                            b["po_number"],
                            b["well_name"],
                            b["district"],
                            b["description"],
                            float(b["budget_cap_usd"]),
                            float(b["prior_committed_usd"]),
                            float(b.get("warning_threshold_pct", 85.0)),
                            b["approver_role"],
                        ),
                    )

        if conn.execute("SELECT COUNT(*) FROM field_tickets").fetchone()[0] == 0:
            tickets_path = data_dir / "field_tickets.json"
            if tickets_path.exists():
                payload = _load_json_file(tickets_path)
                for t in payload.get("tickets", []):
                    conn.execute(
                        """
                        INSERT INTO field_tickets (
                            ticket_id, vendor_id, vendor_name, msa_number, afe_id, po_number,
                            well_name, service_date, submitted_at, field_signer, work_summary,
                            workflow_status, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            t["ticket_id"],
                            t["vendor_id"],
                            t["vendor_name"],
                            t["msa_number"],
                            t["afe_id"],
                            t["po_number"],
                            t["well_name"],
                            t["service_date"],
                            t["submitted_at"],
                            t["field_signer"],
                            t["work_summary"],
                            t["workflow_status"],
                            t["submitted_at"],
                        ),
                    )
                    for line in t.get("line_items", []):
                        conn.execute(
                            """
                            INSERT INTO ticket_line_items (
                                ticket_id, line_no, rate_code, description, qty, unit,
                                multiplier, billed_rate_usd, ot_preapproved
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                t["ticket_id"],
                                int(line["line_no"]),
                                line["rate_code"],
                                line["description"],
                                float(line["qty"]),
                                line["unit"],
                                float(line.get("multiplier", 1.0)),
                                float(line["billed_rate_usd"]),
                                1 if line.get("ot_preapproved") else 0,
                            ),
                        )

        if conn.execute("SELECT COUNT(*) FROM audit_trail").fetchone()[0] == 0:
            seed_events: Tuple[Tuple[Any, ...], ...] = (
                (
                    "AUD-SEED-001",
                    "FT-2026-8808",
                    "approve",
                    "open",
                    "approved",
                    "t.nguyen@permian-demo.example",
                    "hitl-approval",
                    0.0,
                    "Clean pass verified against MSA-2026-037 rate schedule.",
                    "2026-11-23T11:15:00Z",
                ),
                (
                    "AUD-SEED-002",
                    "FT-2026-8809",
                    "approve",
                    "open",
                    "approved",
                    "m.delgado@permian-demo.example",
                    "hitl-approval",
                    0.0,
                    "Volume tickets matched SWD disposal logs; auto-pass confirmed.",
                    "2026-11-24T09:30:00Z",
                ),
            )
            conn.executemany(
                """
                INSERT INTO audit_trail (
                    action_id, ticket_id, action, previous_status, new_status,
                    actor, mode, variance_usd, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                seed_events,
            )

    def list_msa_rates(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect_sqlite() as conn:
            rows = conn.execute(
                "SELECT * FROM msa_rates ORDER BY vendor_id ASC, rate_code ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_afe_budgets(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect_sqlite() as conn:
            rows = conn.execute("SELECT * FROM afe_budgets ORDER BY afe_id ASC").fetchall()
            return [dict(r) for r in rows]

    def list_tickets(self, *, limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock, self._connect_sqlite() as conn:
            ticket_rows = conn.execute(
                "SELECT * FROM field_tickets ORDER BY service_date ASC, ticket_id ASC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
            line_rows = conn.execute(
                "SELECT * FROM ticket_line_items ORDER BY ticket_id ASC, line_no ASC"
            ).fetchall()
            lines_by_ticket: Dict[str, List[Dict[str, Any]]] = {}
            for lr in line_rows:
                item = dict(lr)
                item["ot_preapproved"] = bool(item.get("ot_preapproved"))
                lines_by_ticket.setdefault(item["ticket_id"], []).append(item)

            out: List[Dict[str, Any]] = []
            for tr in ticket_rows:
                t = dict(tr)
                t["line_items"] = lines_by_ticket.get(t["ticket_id"], [])
                out.append(t)
            return out

    def get_ticket(self, ticket_id: str) -> Optional[Dict[str, Any]]:
        tid = (ticket_id or "").strip()
        if not tid:
            return None
        with self._lock, self._connect_sqlite() as conn:
            row = conn.execute(
                "SELECT * FROM field_tickets WHERE ticket_id = ?",
                (tid,),
            ).fetchone()
            if row is None:
                return None
            line_rows = conn.execute(
                "SELECT * FROM ticket_line_items WHERE ticket_id = ? ORDER BY line_no ASC",
                (tid,),
            ).fetchall()
            ticket = dict(row)
            ticket["line_items"] = [
                {**dict(lr), "ot_preapproved": bool(lr["ot_preapproved"])} for lr in line_rows
            ]
            return ticket

    def update_ticket_status(
        self,
        *,
        ticket_id: str,
        action: str,
        new_status: str,
        actor: str,
        mode: str,
        variance_usd: float,
        note: str,
    ) -> Dict[str, Any]:
        """Atomically update a ticket status and append an immutable audit_trail row."""
        now = _utc_iso()
        action_id = f"AUD-{uuid.uuid4().hex[:10].upper()}"
        with self._lock, self._connect_sqlite() as conn:
            row = conn.execute(
                "SELECT workflow_status FROM field_tickets WHERE ticket_id = ?",
                (ticket_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Ticket '{ticket_id}' not found.")
            prev_status = str(row["workflow_status"])
            conn.execute(
                "UPDATE field_tickets SET workflow_status = ?, updated_at = ? WHERE ticket_id = ?",
                (new_status, now, ticket_id),
            )
            conn.execute(
                """
                INSERT INTO audit_trail (
                    action_id, ticket_id, action, previous_status, new_status,
                    actor, mode, variance_usd, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    ticket_id,
                    action,
                    prev_status,
                    new_status,
                    actor,
                    mode,
                    round(float(variance_usd), 2),
                    note,
                    now,
                ),
            )
            conn.execute("UPDATE sync_state SET state_version = state_version + 1 WHERE id = 1")
            conn.commit()
        return {
            "action_id": action_id,
            "ticket_id": ticket_id,
            "action": action,
            "previous_status": prev_status,
            "new_status": new_status,
            "actor": actor,
            "mode": mode,
            "variance_usd": round(float(variance_usd), 2),
            "note": note,
            "created_at": now,
        }

    def get_audit_trail(self, *, limit: int = 100, ticket_id: str = "") -> List[Dict[str, Any]]:
        with self._lock, self._connect_sqlite() as conn:
            if ticket_id:
                rows = conn.execute(
                    "SELECT * FROM audit_trail WHERE ticket_id = ? ORDER BY id DESC LIMIT ?",
                    (ticket_id, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_trail ORDER BY id DESC LIMIT ?",
                    (max(1, min(limit, 500)),),
                ).fetchall()
            return [dict(r) for r in rows]

    def save_draft(
        self,
        *,
        ticket_id: str,
        kind: str,
        provenance: str,
        subject: str,
        body: str,
        created_by: str,
    ) -> Dict[str, Any]:
        now = _utc_iso()
        with self._lock, self._connect_sqlite() as conn:
            cur = conn.execute(
                """
                INSERT INTO dispute_drafts (ticket_id, kind, provenance, subject, body, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ticket_id, kind, provenance, subject, body, created_by, now),
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "ticket_id": ticket_id,
                "kind": kind,
                "provenance": provenance,
                "subject": subject,
                "body": body,
                "created_by": created_by,
                "created_at": now,
            }

    def list_drafts(self, *, ticket_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock, self._connect_sqlite() as conn:
            if ticket_id:
                rows = conn.execute(
                    "SELECT * FROM dispute_drafts WHERE ticket_id = ? ORDER BY id DESC LIMIT ?",
                    (ticket_id, max(1, min(limit, 100))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM dispute_drafts ORDER BY id DESC LIMIT ?",
                    (max(1, min(limit, 100)),),
                ).fetchall()
            return [dict(r) for r in rows]

    def execute_safe_query(self, sql: str, *, max_rows: int = 50) -> Dict[str, Any]:
        validate_read_only_sql(sql)
        capped = max(1, min(int(max_rows), self.max_rows))
        if self.provider == "external" and self._connector is not None:
            rows = self._connector.query(sql, max_rows=capped)
            return {"status": "SUCCESS", "provider": "external", "row_count": len(rows), "rows": rows}
        with self._lock, self._connect_sqlite() as conn:
            cur = conn.execute(sql)
            cols = [desc[0] for desc in (cur.description or [])]
            fetched = cur.fetchmany(capped)
            rows = [{cols[i]: r[i] for i in range(len(cols))} for r in fetched]
            return {"status": "SUCCESS", "provider": "inbuilt", "row_count": len(rows), "columns": cols, "rows": rows}

    def get_sync_state(self) -> Dict[str, Any]:
        with self._lock, self._connect_sqlite() as conn:
            row = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
            if row is None:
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
                "cursor": str(row["cursor"] or ""),
                "last_synced_at": str(row["last_synced_at"] or ""),
                "last_error": str(row["last_error"] or ""),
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
        with self._lock, self._connect_sqlite() as conn:
            if sync_in_progress is not None:
                conn.execute("UPDATE sync_state SET sync_in_progress = ? WHERE id = 1", (1 if sync_in_progress else 0,))
            if increment_version:
                conn.execute("UPDATE sync_state SET state_version = state_version + 1 WHERE id = 1")
            if cursor is not None:
                conn.execute("UPDATE sync_state SET cursor = ? WHERE id = 1", (cursor,))
            if last_synced_at is not None:
                conn.execute("UPDATE sync_state SET last_synced_at = ? WHERE id = 1", (last_synced_at,))
            if last_error is not None:
                conn.execute("UPDATE sync_state SET last_error = ? WHERE id = 1", (last_error,))
            conn.commit()
        return self.get_sync_state()

    def status_summary(self) -> Dict[str, Any]:
        if self.provider == "external":
            return {
                "provider": "external",
                "backend": "External SQL (DBConnector)",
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
