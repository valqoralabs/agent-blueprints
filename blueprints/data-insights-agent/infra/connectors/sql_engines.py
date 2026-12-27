"""Multi-engine read-only SQL adapters (PostgreSQL, MySQL, SQL Server/Azure SQL, BigQuery, Snowflake)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

SUPPORTED_SQL_ENGINES: Tuple[str, ...] = ("postgresql", "mssql", "mysql", "snowflake", "bigquery")

_ENGINE_ALIASES = {
    "pg": "postgresql",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "azure_sql": "mssql",
    "azuresql": "mssql",
    "tsql": "mssql",
    "bigquery": "bigquery",
    "bq": "bigquery",
    "snowflake": "snowflake",
    "sf": "snowflake",
}

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$-]{0,127}$")
_MUTATION_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|RENAME|MERGE|EXEC|EXECUTE|COPY|LOCK|VACUUM|REINDEX|CALL|COMMENT|ATTACH|PRAGMA|PUT|REMOVE|UNDROP|CLONE|SET|USE)\b",
    re.IGNORECASE,
)


def validate_sql_read_only(query: str) -> None:
    """Fail-closed SQL guardrail permitting only single read-only SELECT / WITH / EXPLAIN queries."""
    clean = (query or "").strip()
    if not clean:
        raise ValueError("SQL query cannot be empty.")
    stripped = re.sub(r"--[^\n]*", " ", clean)
    stripped = re.sub(r"//[^\n]*", " ", stripped)
    stripped = re.sub(r"/\*.*?\*/", " ", stripped, flags=re.DOTALL)
    stripped = re.sub(r"'(?:''|\\.|[^'\\])*'", "''", stripped)
    if ";" in stripped.rstrip(";"):
        raise PermissionError("Multiple SQL statements are not permitted in read-only query mode.")
    match = _MUTATION_KEYWORDS.search(stripped)
    if match:
        raise PermissionError(
            f"[Read-Only SQL Guardrail] Destructive or mutating keyword '{match.group(0).upper()}' is blocked."
        )
    tokens = stripped.split()
    first = tokens[0].upper().rstrip(";") if tokens else ""
    if first not in ("SELECT", "WITH", "EXPLAIN"):
        raise PermissionError(f"[Read-Only SQL Guardrail] Only SELECT/WITH/EXPLAIN queries are allowed (got '{first}').")


def _serialize_val(v: Any) -> Any:
    if v is None or isinstance(v, (bool, str, int, float)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "__float__"):
        try:
            return float(v)
        except Exception:
            pass
    return str(v)


def _serialize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {str(k): _serialize_val(v) for k, v in row.items()}


def _collect_samples(rows: List[Dict[str, Any]], col_names: Sequence[str]) -> Dict[str, List[str]]:
    samples_by_col: Dict[str, List[str]] = {}
    for sr in rows:
        if not isinstance(sr, dict):
            continue
        for cname in col_names:
            val = sr.get(cname)
            if val is None:
                continue
            bucket = samples_by_col.setdefault(cname, [])
            if len(bucket) >= 3:
                continue
            sval = str(val)[:64]
            if sval not in bucket:
                bucket.append(sval)
    return samples_by_col


def normalize_engine_name(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = raw.strip().lower()
    return _ENGINE_ALIASES.get(key)


def detect_external_sql_engine(dsn: str = "", env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Resolve the active external SQL engine from explicit env, DSN scheme, or warehouse env vars."""
    e = os.environ if env is None else env
    explicit = normalize_engine_name(e.get("VALQORA_DATA_ENGINE"))
    if explicit:
        return explicit
    clean_dsn = (dsn or "").strip().lower()
    if clean_dsn:
        scheme = clean_dsn.split("://", 1)[0].split("+", 1)[0]
        mapped = normalize_engine_name(scheme)
        if mapped:
            return mapped
    if (e.get("BIGQUERY_PROJECT_ID") or "").strip():
        return "bigquery"
    if (e.get("SNOWFLAKE_ACCOUNT") or "").strip():
        return "snowflake"
    return None


def dialect_prompt_rule_for_engine(engine: str) -> str:
    eng = normalize_engine_name(engine) or (engine or "sqlite").strip().lower()
    if eng == "postgresql":
        return "Use strict PostgreSQL SELECT syntax (e.g. `NOW() - INTERVAL '24 hours'`, `ROUND((x)::numeric, 2)`, double-quoted identifiers only if needed — never SQLite `datetime()` or `strftime()`)."
    if eng == "mssql":
        return "Use strict SQL Server / Azure SQL (T-SQL) SELECT syntax (e.g. `SELECT TOP 50 ...`, `DATEADD(hour, -24, GETUTCDATE())`, `[table]` brackets — never `LIMIT` or `ILIKE`)."
    if eng == "mysql":
        return "Use strict MySQL SELECT syntax (e.g. `LIMIT 50`, `NOW() - INTERVAL 24 HOUR`, backtick `` `table` `` identifiers — never `::numeric` casts or `ILIKE`)."
    if eng == "bigquery":
        return "Use strict BigQuery Standard SQL SELECT syntax (backtick `` `dataset.table` `` identifiers, `TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 24 HOUR)`, `SAFE_DIVIDE(a, b)`, `LIMIT 50`)."
    if eng == "snowflake":
        return "Use strict Snowflake SQL SELECT syntax (`DATEADD(hour, -24, CURRENT_TIMESTAMP())`, `IFF(cond, a, b)`, `LIMIT 50`)."
    return "Use clean read-only SQLite SELECT syntax."


class ExternalSQLAdapter(ABC):
    """Unified interface for read-only external SQL engines and cloud data warehouses."""

    engine: str = "external"
    origin_label: str = "external_sql"
    backend_label: str = "External SQL"
    read_only: bool = True

    @abstractmethod
    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Run a validated read-only query."""

    @abstractmethod
    def profile_tables(self) -> List[Dict[str, Any]]:
        """Introspect schema, row counts, and sample values for analyst Data Dictionary."""

    def status_summary(self, dsn_env: str = "VALQORA_CUSTOMER_DB_DSN") -> Dict[str, Any]:
        return {
            "provider": "external",
            "engine": self.engine,
            "backend": self.backend_label,
            "dsn_env": dsn_env,
            "read_only": self.read_only,
            "location": dsn_env,
            "supported_engines": list(SUPPORTED_SQL_ENGINES),
        }


def _safe_dsn_location(dsn: str, fallback: str = "") -> str:
    """Extract credential-free host:port/database hint from a DSN."""
    clean = (dsn or "").strip()
    if not clean:
        return fallback
    try:
        parsed = urllib.parse.urlparse(clean)
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        db = (parsed.path or "").lstrip("/")
        if host:
            return f"{host}{port}/{db}" if db else f"{host}{port}"
    except Exception:
        pass
    return fallback


class PostgresSQLAdapter(ExternalSQLAdapter):
    engine = "postgresql"
    origin_label = "external_postgres"
    backend_label = "PostgreSQL (read-only)"

    def __init__(self, dsn: str, *, max_rows_default: int = 200, connector: Any = None) -> None:
        self.dsn = dsn
        self.max_rows_default = max(1, min(int(max_rows_default or 200), 500))
        if connector is not None:
            self._connector = connector
        else:
            from valqora.connectors import DBConnector

            self._connector = DBConnector(dsn=dsn, lazy_connect=True, max_rows_default=self.max_rows_default)

    def status_summary(self, dsn_env: str = "VALQORA_CUSTOMER_DB_DSN") -> Dict[str, Any]:
        s = super().status_summary(dsn_env=dsn_env)
        hint = _safe_dsn_location(self.dsn, fallback="")
        if hint:
            s["location"] = hint
            s["location_hint"] = hint
        return s

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        validate_sql_read_only(query)
        limit = max(1, min(int(max_rows or self.max_rows_default), 500))
        res = self._connector.execute_safe_query(query, params=params, max_rows=limit)
        res.setdefault("engine", self.engine)
        res.setdefault("provider", "external")
        return res

    def profile_tables(self) -> List[Dict[str, Any]]:
        tables_res = self.execute_safe_query(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type IN ('BASE TABLE', 'VIEW')
            ORDER BY table_name
            """,
            max_rows=200,
        )
        cols_res = self.execute_safe_query(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position
            """,
            max_rows=500,
        )
        table_names = [
            str(r.get("table_name") or "").strip()
            for r in (tables_res.get("data") or [])
            if isinstance(r, dict) and _SAFE_IDENT_RE.match(str(r.get("table_name") or "").strip())
        ]
        cols_by_table: Dict[str, List[Tuple[str, str]]] = {}
        for r in cols_res.get("data") or []:
            if not isinstance(r, dict):
                continue
            tn = str(r.get("table_name") or "").strip()
            cn = str(r.get("column_name") or "").strip()
            ct = str(r.get("data_type") or "TEXT").upper()
            if tn in table_names and _SAFE_IDENT_RE.match(cn):
                cols_by_table.setdefault(tn, []).append((cn, ct))
        out: List[Dict[str, Any]] = []
        for tbl in table_names:
            cnt = 0
            try:
                cr = self.execute_safe_query(f'SELECT COUNT(*) AS cnt FROM "{tbl}"', max_rows=1)
                rows = cr.get("data") or []
                if rows:
                    cnt = int(rows[0].get("cnt") or rows[0].get("count") or 0)
            except Exception:
                cnt = 0
            col_pairs = cols_by_table.get(tbl, [])
            samples: Dict[str, List[str]] = {}
            try:
                sr = self.execute_safe_query(f'SELECT * FROM "{tbl}" LIMIT 25', max_rows=25)
                samples = _collect_samples(sr.get("data") or [], [c for c, _ in col_pairs])
            except Exception:
                samples = {}
            out.append(
                {
                    "table_name": tbl,
                    "row_count": cnt,
                    "column_count": len(col_pairs),
                    "origin": self.origin_label,
                    "columns": [
                        {"column_name": c, "inferred_type": t, "sample_values": samples.get(c, [])}
                        for c, t in col_pairs
                    ],
                }
            )
        return out


class MySQLAdapter(ExternalSQLAdapter):
    engine = "mysql"
    origin_label = "external_mysql"
    backend_label = "MySQL (read-only)"

    def __init__(self, dsn: str, *, max_rows_default: int = 200) -> None:
        self.dsn = dsn
        self.max_rows_default = max(1, min(int(max_rows_default or 200), 500))
        parsed = urllib.parse.urlparse(dsn)
        qs = urllib.parse.parse_qs(parsed.query)
        self.host = parsed.hostname or "localhost"
        self.port = int(parsed.port or 3306)
        self.user = urllib.parse.unquote(parsed.username or "")
        self.password = urllib.parse.unquote(parsed.password or "")
        self.database = (parsed.path or "").lstrip("/")
        ssl_mode = (qs.get("ssl-mode") or qs.get("ssl") or [""])[0].lower()
        self.use_ssl = ssl_mode in ("1", "true", "required", "verify_ca", "verify_identity")

    def _connect(self) -> Any:
        try:
            import pymysql  # type: ignore
            import pymysql.cursors  # type: ignore
        except ImportError as exc:
            raise RuntimeError("MySQL support requires 'pymysql' (install from requirements.txt).") from exc
        kwargs: Dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "connect_timeout": 5,
            "read_timeout": 10,
            "cursorclass": pymysql.cursors.DictCursor,
            "autocommit": False,
        }
        if self.use_ssl:
            kwargs["ssl"] = {}
        conn = pymysql.connect(**kwargs)
        with conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")
        return conn

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        validate_sql_read_only(query)
        limit = max(1, min(int(max_rows or self.max_rows_default), 500))
        t0 = time.perf_counter()
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = [_serialize_row(dict(r)) for r in cur.fetchmany(limit)]
        finally:
            try:
                conn.rollback()
            except Exception:
                pass
            conn.close()
        return {
            "status": "SUCCESS",
            "provider": "external",
            "engine": self.engine,
            "rows_returned": len(rows),
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "row_limit_applied": limit,
            "data": rows,
            "safety": "READ_ONLY_VERIFIED",
        }

    def status_summary(self, dsn_env: str = "VALQORA_CUSTOMER_DB_DSN") -> Dict[str, Any]:
        s = super().status_summary(dsn_env=dsn_env)
        hint = f"{self.host}:{self.port}/{self.database}".rstrip("/")
        s["location"] = hint
        s["location_hint"] = hint
        return s

    def profile_tables(self) -> List[Dict[str, Any]]:
        tables_res = self.execute_safe_query(
            """
            SELECT TABLE_NAME AS table_name
            FROM information_schema.tables
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE IN ('BASE TABLE', 'VIEW')
            ORDER BY TABLE_NAME
            """,
            max_rows=200,
        )
        cols_res = self.execute_safe_query(
            """
            SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name, DATA_TYPE AS data_type
            FROM information_schema.columns
            WHERE TABLE_SCHEMA = DATABASE()
            ORDER BY TABLE_NAME, ORDINAL_POSITION
            """,
            max_rows=500,
        )
        table_names = [
            str(r.get("table_name") or "").strip()
            for r in (tables_res.get("data") or [])
            if isinstance(r, dict) and _SAFE_IDENT_RE.match(str(r.get("table_name") or "").strip())
        ]
        cols_by_table: Dict[str, List[Tuple[str, str]]] = {}
        for r in cols_res.get("data") or []:
            if not isinstance(r, dict):
                continue
            tn = str(r.get("table_name") or "").strip()
            cn = str(r.get("column_name") or "").strip()
            ct = str(r.get("data_type") or "TEXT").upper()
            if tn in table_names and _SAFE_IDENT_RE.match(cn):
                cols_by_table.setdefault(tn, []).append((cn, ct))
        out: List[Dict[str, Any]] = []
        for tbl in table_names:
            cnt = 0
            try:
                cr = self.execute_safe_query(f"SELECT COUNT(*) AS cnt FROM `{tbl}`", max_rows=1)
                rows = cr.get("data") or []
                if rows:
                    cnt = int(rows[0].get("cnt") or 0)
            except Exception:
                cnt = 0
            col_pairs = cols_by_table.get(tbl, [])
            samples: Dict[str, List[str]] = {}
            try:
                sr = self.execute_safe_query(f"SELECT * FROM `{tbl}` LIMIT 25", max_rows=25)
                samples = _collect_samples(sr.get("data") or [], [c for c, _ in col_pairs])
            except Exception:
                samples = {}
            out.append(
                {
                    "table_name": tbl,
                    "row_count": cnt,
                    "column_count": len(col_pairs),
                    "origin": self.origin_label,
                    "columns": [
                        {"column_name": c, "inferred_type": t, "sample_values": samples.get(c, [])}
                        for c, t in col_pairs
                    ],
                }
            )
        return out


class MSSQLAdapter(ExternalSQLAdapter):
    engine = "mssql"
    origin_label = "external_mssql"
    backend_label = "SQL Server / Azure SQL (read-only)"

    def __init__(self, dsn: str, *, max_rows_default: int = 200) -> None:
        self.dsn = dsn
        self.max_rows_default = max(1, min(int(max_rows_default or 200), 500))
        parsed = urllib.parse.urlparse(dsn)
        qs = urllib.parse.parse_qs(parsed.query)
        self.server = parsed.hostname or "localhost"
        self.port = int(parsed.port or 1433)
        self.user = urllib.parse.unquote(parsed.username or "")
        self.password = urllib.parse.unquote(parsed.password or "")
        self.database = (parsed.path or "").lstrip("/")
        self.schema = (qs.get("schema") or ["dbo"])[0]
        enc = (qs.get("encrypt") or [""])[0].lower()
        self.encrypt = enc in ("1", "true", "yes") or self.server.lower().endswith(".database.windows.net")

    def _connect(self) -> Any:
        try:
            import pymssql  # type: ignore
        except ImportError as exc:
            raise RuntimeError("SQL Server / Azure SQL support requires 'pymssql' (install from requirements.txt).") from exc
        kwargs: Dict[str, Any] = {
            "server": self.server,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "database": self.database,
            "login_timeout": 5,
            "timeout": 10,
            "as_dict": True,
            "tds_version": "7.4",
        }
        if self.encrypt:
            kwargs["encryption"] = "require"
        return pymssql.connect(**kwargs)

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        validate_sql_read_only(query)
        limit = max(1, min(int(max_rows or self.max_rows_default), 500))
        t0 = time.perf_counter()
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = [_serialize_row(dict(r)) for r in cur.fetchmany(limit)]
        finally:
            conn.close()
        return {
            "status": "SUCCESS",
            "provider": "external",
            "engine": self.engine,
            "rows_returned": len(rows),
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "row_limit_applied": limit,
            "data": rows,
            "safety": "READ_ONLY_VERIFIED",
        }

    def status_summary(self, dsn_env: str = "VALQORA_CUSTOMER_DB_DSN") -> Dict[str, Any]:
        s = super().status_summary(dsn_env=dsn_env)
        hint = f"{self.server}:{self.port}/{self.database}".rstrip("/")
        s["location"] = hint
        s["location_hint"] = hint
        return s

    def profile_tables(self) -> List[Dict[str, Any]]:
        tables_res = self.execute_safe_query(
            """
            SELECT TABLE_SCHEMA AS table_schema, TABLE_NAME AS table_name
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW') AND TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME
            """,
            params=(self.schema,),
            max_rows=200,
        )
        cols_res = self.execute_safe_query(
            """
            SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name, DATA_TYPE AS data_type
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME, ORDINAL_POSITION
            """,
            params=(self.schema,),
            max_rows=500,
        )
        table_names = [
            str(r.get("table_name") or "").strip()
            for r in (tables_res.get("data") or [])
            if isinstance(r, dict) and _SAFE_IDENT_RE.match(str(r.get("table_name") or "").strip())
        ]
        cols_by_table: Dict[str, List[Tuple[str, str]]] = {}
        for r in cols_res.get("data") or []:
            if not isinstance(r, dict):
                continue
            tn = str(r.get("table_name") or "").strip()
            cn = str(r.get("column_name") or "").strip()
            ct = str(r.get("data_type") or "TEXT").upper()
            if tn in table_names and _SAFE_IDENT_RE.match(cn):
                cols_by_table.setdefault(tn, []).append((cn, ct))
        safe_schema = self.schema if _SAFE_IDENT_RE.match(self.schema) else "dbo"
        out: List[Dict[str, Any]] = []
        for tbl in table_names:
            cnt = 0
            try:
                cr = self.execute_safe_query(f"SELECT COUNT(*) AS cnt FROM [{safe_schema}].[{tbl}]", max_rows=1)
                rows = cr.get("data") or []
                if rows:
                    cnt = int(rows[0].get("cnt") or 0)
            except Exception:
                cnt = 0
            col_pairs = cols_by_table.get(tbl, [])
            samples: Dict[str, List[str]] = {}
            try:
                sr = self.execute_safe_query(f"SELECT TOP 25 * FROM [{safe_schema}].[{tbl}]", max_rows=25)
                samples = _collect_samples(sr.get("data") or [], [c for c, _ in col_pairs])
            except Exception:
                samples = {}
            out.append(
                {
                    "table_name": tbl,
                    "row_count": cnt,
                    "column_count": len(col_pairs),
                    "origin": self.origin_label,
                    "columns": [
                        {"column_name": c, "inferred_type": t, "sample_values": samples.get(c, [])}
                        for c, t in col_pairs
                    ],
                }
            )
        return out


class BigQueryAdapter(ExternalSQLAdapter):
    engine = "bigquery"
    origin_label = "external_bigquery"
    backend_label = "Google BigQuery (read-only, dry-run cost-capped)"

    def __init__(
        self,
        *,
        project_id: Optional[str] = None,
        dataset: Optional[str] = None,
        credentials_json: Optional[str] = None,
        location: Optional[str] = None,
        max_rows_default: int = 200,
        connector: Any = None,
    ) -> None:
        self.project_id = (project_id or os.getenv("BIGQUERY_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()
        self.dataset = (dataset or os.getenv("BIGQUERY_DATASET") or "").strip()
        self.credentials_json = credentials_json or os.getenv("BIGQUERY_CREDENTIALS_JSON") or ""
        self.location = (location or os.getenv("BIGQUERY_LOCATION") or "").strip() or None
        self.max_rows_default = max(1, min(int(max_rows_default or 200), 500))
        self._connector = connector

    def _ensure_connector(self) -> Any:
        if self._connector is not None:
            return self._connector
        from valqora.connectors import BigQueryConnector

        self._connector = BigQueryConnector(
            project_id=self.project_id or None,
            credentials_json=self.credentials_json or None,
            location=self.location,
            max_rows_default=self.max_rows_default,
            lazy_connect=True,
        )
        return self._connector

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        validate_sql_read_only(query)
        limit = max(1, min(int(max_rows or self.max_rows_default), 500))
        conn = self._ensure_connector()
        res = conn.execute_safe_query(query, max_rows=limit)
        res.setdefault("engine", self.engine)
        res.setdefault("provider", "external")
        return res

    def profile_tables(self) -> List[Dict[str, Any]]:
        conn = self._ensure_connector()
        datasets = [self.dataset] if self.dataset else list(conn.list_datasets())[:5]
        out: List[Dict[str, Any]] = []
        for ds in datasets:
            for tbl in conn.list_tables(ds):
                schema = conn.get_table_schema(ds, tbl)
                cols = [
                    {
                        "column_name": str(c.get("column_name") or c.get("name") or ""),
                        "inferred_type": str(c.get("data_type") or c.get("type") or "STRING").upper(),
                        "sample_values": [],
                    }
                    for c in (schema or [])
                    if isinstance(c, dict) and (c.get("column_name") or c.get("name"))
                ]
                out.append(
                    {
                        "table_name": f"{ds}__{tbl}" if len(datasets) > 1 else tbl,
                        "row_count": 0,
                        "column_count": len(cols),
                        "origin": self.origin_label,
                        "columns": cols,
                    }
                )
        return out

    def status_summary(self, dsn_env: str = "BIGQUERY_PROJECT_ID") -> Dict[str, Any]:
        s = super().status_summary(dsn_env="BIGQUERY_PROJECT_ID")
        s["location"] = self.dataset or self.project_id or "BIGQUERY_PROJECT_ID"
        return s


class SnowflakeAdapter(ExternalSQLAdapter):
    engine = "snowflake"
    origin_label = "external_snowflake"
    backend_label = "Snowflake (read-only, EXPLAIN cost-capped)"

    def __init__(
        self,
        *,
        account: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        warehouse: Optional[str] = None,
        database: Optional[str] = None,
        schema: Optional[str] = None,
        role: Optional[str] = None,
        max_rows_default: int = 200,
        connector: Any = None,
    ) -> None:
        self.account = (account if account is not None else os.getenv("SNOWFLAKE_ACCOUNT") or "").strip()
        self.user = (user if user is not None else os.getenv("SNOWFLAKE_USER") or "").strip()
        self.password = password if password is not None else (os.getenv("SNOWFLAKE_PASSWORD") or "")
        self.warehouse = (warehouse if warehouse is not None else os.getenv("SNOWFLAKE_WAREHOUSE") or "").strip()
        self.database = (database if database is not None else os.getenv("SNOWFLAKE_DATABASE") or "").strip()
        self.schema = (schema if schema is not None else os.getenv("SNOWFLAKE_SCHEMA") or "PUBLIC").strip() or "PUBLIC"
        self.role = (role if role is not None else os.getenv("SNOWFLAKE_ROLE") or "").strip()
        self.max_rows_default = max(1, min(int(max_rows_default or 200), 500))
        self._connector = connector

    def _ensure_connector(self) -> Any:
        if self._connector is not None:
            return self._connector
        from valqora.connectors import SnowflakeConnector

        kwargs: Dict[str, Any] = {
            "max_rows_default": self.max_rows_default,
            "lazy_connect": True,
        }
        for key, val in (
            ("account", self.account),
            ("user", self.user),
            ("password", self.password),
            ("warehouse", self.warehouse),
            ("database", self.database),
            ("schema", self.schema),
            ("role", self.role),
        ):
            if val:
                kwargs[key] = val
        try:
            self._connector = SnowflakeConnector(**kwargs)
        except TypeError:
            self._connector = SnowflakeConnector(max_rows_default=self.max_rows_default, lazy_connect=True)
        return self._connector

    def execute_safe_query(
        self,
        query: str,
        params: Optional[Union[Sequence[Any], Dict[str, Any]]] = None,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        validate_sql_read_only(query)
        limit = max(1, min(int(max_rows or self.max_rows_default), 500))
        conn = self._ensure_connector()
        res = conn.execute_safe_query(query, max_rows=limit)
        res.setdefault("engine", self.engine)
        res.setdefault("provider", "external")
        return res

    def profile_tables(self) -> List[Dict[str, Any]]:
        conn = self._ensure_connector()
        out: List[Dict[str, Any]] = []
        for tbl in conn.list_tables(schema=self.schema):
            schema = conn.get_table_schema(tbl, schema=self.schema)
            cols = [
                {
                    "column_name": str(c.get("column_name") or "").lower(),
                    "inferred_type": str(c.get("data_type") or "TEXT").upper(),
                    "sample_values": [],
                }
                for c in (schema or [])
                if isinstance(c, dict) and c.get("column_name")
            ]
            out.append(
                {
                    "table_name": str(tbl).lower(),
                    "row_count": 0,
                    "column_count": len(cols),
                    "origin": self.origin_label,
                    "columns": cols,
                }
            )
        return out

    def status_summary(self, dsn_env: str = "SNOWFLAKE_ACCOUNT") -> Dict[str, Any]:
        s = super().status_summary(dsn_env="SNOWFLAKE_ACCOUNT")
        loc = f"{self.database}.{self.schema}".strip(".") or self.account or "SNOWFLAKE_ACCOUNT"
        s["location"] = loc
        s["location_hint"] = loc
        return s


def _build_dsn_from_params(engine: str, params: Mapping[str, Any]) -> str:
    direct = str(params.get("dsn") or "").strip()
    if direct:
        return direct
    host = str(params.get("host") or "").strip()
    database = str(params.get("database") or "").strip()
    username = urllib.parse.quote(str(params.get("username") or params.get("user") or ""), safe="")
    password = urllib.parse.quote(str(params.get("password") or ""), safe="")
    if not host or not database:
        raise ValueError(f"Provide either a DSN or host and database for {engine}.")
    default_port = {"postgresql": 5432, "mysql": 3306, "mssql": 1433}[engine]
    port_raw = params.get("port")
    port = int(port_raw) if str(port_raw or "").strip() else default_port
    auth = f"{username}:{password}@" if username else ""
    qs_parts: List[str] = []
    if engine == "mssql":
        schema = str(params.get("schema") or "").strip()
        if schema:
            qs_parts.append(f"schema={urllib.parse.quote(schema, safe='')}")
        if params.get("ssl") is True or str(params.get("ssl") or "").lower() in ("1", "true", "yes", "require"):
            qs_parts.append("encrypt=true")
    elif engine == "mysql":
        if params.get("ssl") is True or str(params.get("ssl") or "").lower() in ("1", "true", "yes", "require"):
            qs_parts.append("ssl-mode=required")
    elif engine == "postgresql":
        if params.get("ssl") is True or str(params.get("ssl") or "").lower() in ("1", "true", "yes", "require"):
            qs_parts.append("sslmode=require")
    qs = f"?{'&'.join(qs_parts)}" if qs_parts else ""
    return f"{engine}://{auth}{host}:{port}/{urllib.parse.quote(database, safe='')}{qs}"


def build_sql_adapter_from_params(
    engine: str,
    params: Mapping[str, Any],
    *,
    max_rows_default: int = 200,
) -> ExternalSQLAdapter:
    """Instantiate a read-only external SQL adapter from structured UI/API parameters."""
    norm = normalize_engine_name(engine)
    if not norm:
        raise ValueError(f"Unsupported SQL engine '{engine}'. Expected one of: {', '.join(SUPPORTED_SQL_ENGINES)}.")
    if norm == "bigquery":
        project_id = str(params.get("project_id") or "").strip()
        if not project_id:
            raise ValueError("BigQuery requires 'project_id'.")
        return BigQueryAdapter(
            project_id=project_id,
            dataset=str(params.get("dataset") or "").strip(),
            credentials_json=str(params.get("credentials_json") or "").strip(),
            location=str(params.get("location") or "").strip() or None,
            max_rows_default=max_rows_default,
        )
    if norm == "snowflake":
        account = str(params.get("account") or "").strip()
        if not account:
            raise ValueError("Snowflake requires 'account'.")
        return SnowflakeAdapter(
            account=account,
            user=str(params.get("user") or params.get("username") or "").strip(),
            password=str(params.get("password") or ""),
            warehouse=str(params.get("warehouse") or "").strip(),
            database=str(params.get("database") or "").strip(),
            schema=str(params.get("schema") or "PUBLIC").strip() or "PUBLIC",
            role=str(params.get("role") or "").strip(),
            max_rows_default=max_rows_default,
        )
    dsn = _build_dsn_from_params(norm, params)
    if norm == "mysql":
        return MySQLAdapter(dsn=dsn, max_rows_default=max_rows_default)
    if norm == "mssql":
        return MSSQLAdapter(dsn=dsn, max_rows_default=max_rows_default)
    return PostgresSQLAdapter(dsn=dsn, max_rows_default=max_rows_default)


def build_external_sql_adapter(config: Any) -> Optional[ExternalSQLAdapter]:
    """Instantiate the matching read-only SQL adapter for the active RuntimeConfig."""
    if getattr(config.data, "provider", "inbuilt") != "external":
        return None
    dsn_env = config.data.external_dsn_env
    dsn = (os.getenv(dsn_env) or "").strip()
    engine = detect_external_sql_engine(dsn, os.environ) or normalize_engine_name(getattr(config.data, "engine", ""))
    max_rows = int(getattr(config.data, "max_rows", 200))

    if engine == "bigquery":
        return BigQueryAdapter(max_rows_default=max_rows)
    if engine == "snowflake":
        return SnowflakeAdapter(max_rows_default=max_rows)
    if not dsn:
        raise ValueError(
            f"data.provider='external' requires '{dsn_env}' (or BIGQUERY_PROJECT_ID / SNOWFLAKE_ACCOUNT)."
        )
    if engine == "mysql":
        return MySQLAdapter(dsn=dsn, max_rows_default=max_rows)
    if engine == "mssql":
        return MSSQLAdapter(dsn=dsn, max_rows_default=max_rows)
    return PostgresSQLAdapter(dsn=dsn, max_rows_default=max_rows)
