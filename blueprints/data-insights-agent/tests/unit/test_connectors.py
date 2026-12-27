"""Unit tests for multi-engine SQL adapters, Parquet ingestion, OCR fallback, and cloud drive sync."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig, load_config
from infra.connectors.cloud_drives import CloudDriveManager, GoogleDriveConnector, OneDriveConnector, SharePointConnector
from infra.connectors.sql_engines import (
    BigQueryAdapter,
    MSSQLAdapter,
    MySQLAdapter,
    SnowflakeAdapter,
    detect_external_sql_engine,
    dialect_prompt_rule_for_engine,
    validate_sql_read_only,
)
from infra.database import DatabaseAdapter
from infra.sources import SourcesStore


def _make_store_and_db(tmp_path: Path):
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    db = DatabaseAdapter(cfg)
    store = SourcesStore(cfg, db=db)
    return cfg, db, store


def test_sql_engine_detection_and_dialect_prompts() -> None:
    assert detect_external_sql_engine("postgresql://ro:pw@host:5432/db", {}) == "postgresql"
    assert detect_external_sql_engine("mysql://ro:pw@host:3306/db", {}) == "mysql"
    assert detect_external_sql_engine("mssql://ro:pw@srv.database.windows.net:1433/db?encrypt=true", {}) == "mssql"
    assert detect_external_sql_engine("sqlserver://ro:pw@host:1433/db", {}) == "mssql"
    assert detect_external_sql_engine("", {"BIGQUERY_PROJECT_ID": "my-gcp-proj"}) == "bigquery"
    assert detect_external_sql_engine("", {"SNOWFLAKE_ACCOUNT": "xy12345.us-east-1"}) == "snowflake"
    assert detect_external_sql_engine("postgresql://a:b@h/d", {"VALQORA_DATA_ENGINE": "mssql"}) == "mssql"

    assert "TOP" in dialect_prompt_rule_for_engine("mssql")
    assert "SAFE_DIVIDE" in dialect_prompt_rule_for_engine("bigquery")
    assert "IFF(" in dialect_prompt_rule_for_engine("snowflake")
    assert "INTERVAL 24 HOUR" in dialect_prompt_rule_for_engine("mysql")


def test_read_only_sql_guardrail_blocks_mutations_across_engines() -> None:
    for bad in ("DELETE FROM users", "DROP TABLE orders", "UPDATE a SET x=1", "SELECT 1; DROP TABLE x", "EXEC sp_help"):
        with pytest.raises(PermissionError):
            validate_sql_read_only(bad)
    validate_sql_read_only("SELECT TOP 10 id, amount FROM [dbo].[invoices]")


def test_mysql_and_mssql_adapters_mocked_query_and_profile() -> None:
    mysql = MySQLAdapter("mysql://ro:pw@db.example:3306/ops?ssl=true")
    assert mysql.use_ssl is True
    fake_mysql_cur = MagicMock()
    fake_mysql_cur.__enter__ = MagicMock(return_value=fake_mysql_cur)
    fake_mysql_cur.__exit__ = MagicMock(return_value=False)
    fake_mysql_cur.fetchmany.side_effect = [
        [{"table_name": "orders"}],
        [{"table_name": "orders", "column_name": "order_id", "data_type": "varchar"}],
        [{"cnt": 42}],
        [{"order_id": "ORD-1"}],
    ]
    fake_mysql_conn = MagicMock()
    fake_mysql_conn.cursor.return_value = fake_mysql_cur
    with patch.object(mysql, "_connect", return_value=fake_mysql_conn):
        tables = mysql.profile_tables()
    assert tables[0]["origin"] == "external_mysql"
    assert tables[0]["row_count"] == 42
    assert tables[0]["columns"][0]["sample_values"] == ["ORD-1"]

    mssql = MSSQLAdapter("mssql://ro:pw@srv.database.windows.net:1433/erp")
    assert mssql.encrypt is True
    fake_ms_cur = MagicMock()
    fake_ms_cur.__enter__ = MagicMock(return_value=fake_ms_cur)
    fake_ms_cur.__exit__ = MagicMock(return_value=False)
    fake_ms_cur.fetchmany.side_effect = [
        [{"table_schema": "dbo", "table_name": "ledger"}],
        [{"table_name": "ledger", "column_name": "acct", "data_type": "nvarchar"}],
        [{"cnt": 15}],
        [{"acct": "1001"}],
    ]
    fake_ms_conn = MagicMock()
    fake_ms_conn.cursor.return_value = fake_ms_cur
    with patch.object(mssql, "_connect", return_value=fake_ms_conn):
        mtables = mssql.profile_tables()
    assert mtables[0]["origin"] == "external_mssql"
    assert mtables[0]["row_count"] == 15


def test_bigquery_and_snowflake_adapters_mocked() -> None:
    fake_bq = MagicMock()
    fake_bq.list_datasets.return_value = ["analytics"]
    fake_bq.list_tables.return_value = ["events"]
    fake_bq.get_table_schema.return_value = [{"column_name": "event_id", "data_type": "STRING"}]
    fake_bq.execute_safe_query.return_value = {"status": "SUCCESS", "data": [{"event_id": "E1"}], "rows_returned": 1}

    bq = BigQueryAdapter(project_id="demo-proj", dataset="analytics", connector=fake_bq)
    b_tables = bq.profile_tables()
    assert b_tables[0]["origin"] == "external_bigquery"
    assert b_tables[0]["table_name"] == "events"
    assert bq.execute_safe_query("SELECT event_id FROM `analytics.events` LIMIT 1")["rows_returned"] == 1

    fake_sf = MagicMock()
    fake_sf.list_tables.return_value = ["INVOICES"]
    fake_sf.get_table_schema.return_value = [{"column_name": "INV_ID", "data_type": "VARCHAR"}]
    fake_sf.execute_safe_query.return_value = {"status": "SUCCESS", "data": [{"INV_ID": "I1"}], "rows_returned": 1}

    sf = SnowflakeAdapter(connector=fake_sf)
    s_tables = sf.profile_tables()
    assert s_tables[0]["origin"] == "external_snowflake"
    assert s_tables[0]["table_name"] == "invoices"
    assert sf.execute_safe_query("SELECT INV_ID FROM INVOICES LIMIT 1")["rows_returned"] == 1


def test_load_config_auto_detects_warehouse_engines(monkeypatch) -> None:
    monkeypatch.delenv("VALQORA_DATA_PROVIDER", raising=False)
    monkeypatch.delenv("VALQORA_DATA_ENGINE", raising=False)
    monkeypatch.delenv("VALQORA_CUSTOMER_DB_DSN", raising=False)
    monkeypatch.delenv("SNOWFLAKE_ACCOUNT", raising=False)
    monkeypatch.setenv("BIGQUERY_PROJECT_ID", "proj-1")
    cfg = load_config()
    assert cfg.data.provider == "external"
    assert cfg.data.engine == "bigquery"


def test_ingest_parquet_via_duckdb(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    _, db, store = _make_store_and_db(tmp_path)

    pq_path = tmp_path / "shipments.parquet"
    dconn = duckdb.connect(":memory:")
    dconn.execute(
        f"COPY (SELECT 'SHP-1' AS id, 'Lagos' AS hub, 120 AS qty UNION ALL SELECT 'SHP-2', 'Abuja', 85) TO '{pq_path}' (FORMAT PARQUET)"
    )
    dconn.close()

    res = store.ingest_parquet("shipments.parquet", pq_path.read_bytes(), description="Shipment identifier")
    assert res["kind"] == "table"
    assert res["table_name"] == "src_shipments"
    assert res["row_count"] == 2

    q = db.execute_safe_query("SELECT id, hub, qty FROM src_shipments ORDER BY qty DESC")
    assert q["rows_returned"] == 2
    assert q["data"][0]["hub"] == "Lagos"
    assert q["data"][0]["qty"] == 120


def test_scanned_pdf_ocr_fallback_and_image_ocr(tmp_path: Path) -> None:
    _, _, store = _make_store_and_db(tmp_path)
    fake_page = MagicMock()
    fake_page.extract_text.return_value = "   "
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page]

    with (
        patch("pypdf.PdfReader", return_value=fake_reader),
        patch("infra.sources._ocr_pdf_page", return_value="Scanned Dispatch Memo 404 APPROVED"),
    ):
        meta = store.ingest_document("scanned_memo.pdf", b"%PDF-1.4 scanned", category="ocr")
    assert meta["chunk_count"] == 1
    hits = store.search_documents("Dispatch Memo 404")
    assert hits[0]["filename"] == "scanned_memo.pdf"
    assert hits[0]["section"] == "Page 1 (OCR)"

    fake_tess = MagicMock()
    fake_tess.image_to_string.return_value = "Receipt Total NGN 45,000"
    with (
        patch("PIL.Image.open", return_value=MagicMock()),
        patch.dict("sys.modules", {"pytesseract": fake_tess}),
    ):
        img_meta = store.ingest_document("receipt.png", b"\x89PNG fake", category="ocr")
    assert img_meta["chunk_count"] == 1
    ihits = store.search_documents("Receipt Total 45,000")
    assert ihits[0]["section"] == "Image (OCR)"


def _sample_docx_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
            ),
        )
    return buf.getvalue()


def test_cloud_drive_connectors_sharepoint_onedrive_gdrive(tmp_path: Path, monkeypatch) -> None:
    _, _, store = _make_store_and_db(tmp_path)

    # SharePoint
    monkeypatch.setenv("SHAREPOINT_SITE_ID", "site-123")
    monkeypatch.setenv("MS_GRAPH_ACCESS_TOKEN", "tok-graph")
    sp_http = MagicMock()
    sp_http.get.side_effect = [
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "value": [
                    {
                        "id": "i1",
                        "name": "SP_Policy.docx",
                        "size": 500,
                        "file": {},
                        "@microsoft.graph.downloadUrl": "https://dl.example/sp",
                    }
                ]
            },
        ),
        MagicMock(raise_for_status=lambda: None, content=_sample_docx_bytes("SharePoint compliance rule 99")),
    ]
    sp_res = SharePointConnector().sync(store, http_client=sp_http)
    assert sp_res["files_synced"] == 1
    assert any(h["filename"] == "SP_Policy.docx" for h in store.search_documents("SharePoint compliance 99"))

    # OneDrive
    monkeypatch.setenv("ONEDRIVE_USER_ID", "ops@example.com")
    od_http = MagicMock()
    od_http.get.side_effect = [
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "value": [
                    {
                        "id": "i2",
                        "name": "OD_Metrics.csv",
                        "size": 100,
                        "file": {},
                        "@microsoft.graph.downloadUrl": "https://dl.example/od",
                    }
                ]
            },
        ),
        MagicMock(raise_for_status=lambda: None, content=b"region,score\nNorth,91\n"),
    ]
    od_res = OneDriveConnector().sync(store, http_client=od_http)
    assert od_res["files_synced"] == 1
    assert any(t["table_name"] == "src_od_metrics" for t in store.profile_tables())

    # Google Drive (auto-export Google Doc -> .docx)
    monkeypatch.setenv("GDRIVE_FOLDER_ID", "fld-abc")
    monkeypatch.setenv("GDRIVE_ACCESS_TOKEN", "tok-gd")
    gd_http = MagicMock()
    gd_http.get.side_effect = [
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "files": [
                    {
                        "id": "g1",
                        "name": "GD_Playbook",
                        "mimeType": "application/vnd.google-apps.document",
                    }
                ]
            },
        ),
        MagicMock(raise_for_status=lambda: None, content=_sample_docx_bytes("Google Drive escalation guideline 77")),
    ]
    gd_res = GoogleDriveConnector().sync(store, http_client=gd_http)
    assert gd_res["files_synced"] == 1
    assert gd_res["synced"] == ["GD_Playbook.docx"]
    assert any(h["filename"] == "GD_Playbook.docx" for h in store.search_documents("escalation guideline 77"))

    # CloudDriveManager status & idempotent re-sync
    mgr = CloudDriveManager()
    st = {c["id"]: c for c in mgr.status()}
    assert st["sharepoint"]["configured"] is True
    assert st["onedrive"]["configured"] is True
    assert st["google_drive"]["configured"] is True


def test_database_table_selection_persistence_and_dictionary_filtering(tmp_path: Path) -> None:
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(
            provider="external",
            engine="postgresql",
            sqlite_path=str(tmp_path / "state.db"),
        ),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    fake_conn = MagicMock()

    def _query(sql: str, params=None, max_rows=200):
        s = sql.lower()
        if "information_schema.tables" in s:
            return {"status": "SUCCESS", "data": [{"table_name": "orders"}, {"table_name": "customers"}]}
        if "information_schema.columns" in s:
            return {
                "status": "SUCCESS",
                "data": [
                    {"table_name": "orders", "column_name": "order_id", "data_type": "text"},
                    {"table_name": "orders", "column_name": "total_ngn", "data_type": "numeric"},
                    {"table_name": "customers", "column_name": "customer_id", "data_type": "text"},
                ],
            }
        if "count(*)" in s:
            return {"status": "SUCCESS", "data": [{"cnt": 10}]}
        return {"status": "SUCCESS", "data": [{"order_id": "O-1", "total_ngn": 500, "customer_id": "C-1"}]}

    fake_conn.execute_safe_query.side_effect = _query
    from infra.connectors.sql_engines import PostgresSQLAdapter

    db = DatabaseAdapter(
        RuntimeConfig(
            agent=cfg.agent,
            data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
            memory=cfg.memory,
            mcp=cfg.mcp,
            sync=cfg.sync,
        )
    )
    adapter = PostgresSQLAdapter("postgresql://ro:s3cr3tpass@db.example.com:5432/analytics", connector=fake_conn)
    status = db.set_external_adapter(adapter)
    assert "s3cr3tpass" not in str(status)
    assert status["location_hint"] == "db.example.com:5432/analytics"

    store = SourcesStore(cfg, db=db, skip_default_seed=True)
    # Initial state: all discovered tables enabled
    all_tbls = store.browse_external_tables(force=True)
    assert {t["table_name"] for t in all_tbls} == {"orders", "customers"}
    assert all(t["selected"] is True for t in all_tbls)
    assert {t["table_name"] for t in store.profile_tables()} == {"orders", "customers"}

    # Add analyst description on customers.customer_id
    store.update_dictionary_entry("customers", "customer_id", "Unique customer identifier", "cid")

    # Select only `orders`
    store.set_selected_external_tables(["orders"])
    assert {t["table_name"] for t in store.profile_tables()} == {"orders"}
    dict_entries = store.get_data_dictionary()
    assert {e["table_name"] for e in dict_entries} == {"orders"}

    # browse_external_tables still returns full catalog with selected flags
    browsed = {t["table_name"]: t["selected"] for t in store.browse_external_tables()}
    assert browsed == {"orders": True, "customers": False}

    # Re-selecting restores analyst description untouched
    store.set_selected_external_tables(None)
    restored = {(e["table_name"], e["column_name"]): e["description"] for e in store.get_data_dictionary()}
    assert restored[("customers", "customer_id")] == "Unique customer identifier"


def test_sharepoint_browse_preview_and_selective_list_import(tmp_path: Path) -> None:
    _, db, store = _make_store_and_db(tmp_path)
    mgr = CloudDriveManager()
    mgr.configure(
        "sharepoint",
        {"site_id": "https://contoso.sharepoint.com/sites/ops", "access_token": "tok-sp-test"},
    )
    st = {c["id"]: c for c in mgr.status()}
    assert st["sharepoint"]["configured"] is True
    assert "tok-sp-test" not in str(st)

    # 1. Browse returns SharePoint List + Document Library table file (skips hidden list)
    browse_http = MagicMock()
    browse_http.get.side_effect = [
        MagicMock(
            status_code=200,
            json=lambda: {
                "value": [
                    {"id": "list-1", "name": "OpsQueue", "displayName": "Ops Queue", "description": "Active cases", "list": {"hidden": False, "template": "genericList"}},
                    {"id": "list-h", "name": "Hidden", "displayName": "Hidden", "list": {"hidden": True, "template": "genericList"}},
                    {"id": "lib-1", "name": "Documents", "displayName": "Documents", "list": {"hidden": False, "template": "documentLibrary"}},
                ]
            },
        ),
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "value": [
                    {"id": "file-1", "name": "Targets.csv", "size": 256, "file": {}},
                ]
            },
        ),
    ]
    items = mgr.browse("sharepoint", http_client=browse_http)
    assert [(i["kind"], i["display_name"]) for i in items] == [
        ("sharepoint_list", "Ops Queue"),
        ("table_file", "Targets.csv"),
    ]

    # 2. Preview SharePoint List structure
    pv_http = MagicMock()
    pv_http.get.side_effect = [
        MagicMock(
            status_code=200,
            json=lambda: {
                "value": [
                    {"name": "Title", "hidden": False},
                    {"name": "Amount", "hidden": False, "number": {}},
                    {"name": "InternalNotes", "hidden": False},
                ]
            },
        ),
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "value": [
                    {"fields": {"@odata.etag": "x", "_UIVersionString": "1.0", "Title": "Lagos Hub", "Amount": "450", "InternalNotes": "skip"}},
                    {"fields": {"@odata.etag": "y", "Title": "Abuja Hub", "Amount": "300", "InternalNotes": "skip"}},
                ]
            },
        ),
    ]
    preview = mgr.preview_item(store, "sharepoint", "list-1", kind="sharepoint_list", name="Ops Queue", http_client=pv_http)
    assert preview["suggested_table_name"] == "src_ops_queue"
    col_names = [c["column_name"] for c in preview["columns"]]
    assert col_names == ["Title", "Amount", "InternalNotes"]

    # 3. Selective import (only Title + Amount, override Amount -> INTEGER, custom table_name)
    imp_http = MagicMock()
    imp_http.get.side_effect = [
        MagicMock(
            raise_for_status=lambda: None,
            json=lambda: {
                "value": [
                    {"fields": {"Title": "Lagos Hub", "Amount": "450", "InternalNotes": "skip"}},
                    {"fields": {"Title": "Abuja Hub", "Amount": "300", "InternalNotes": "skip"}},
                ]
            },
        ),
    ]
    imported = mgr.import_items(
        store,
        "sharepoint",
        [
            {
                "id": "list-1",
                "kind": "sharepoint_list",
                "name": "Ops Queue",
                "table_name": "src_sp_ops_queue",
                "selected_columns": ["Title", "Amount"],
                "column_types": {"Title": "TEXT", "Amount": "INTEGER"},
            }
        ],
        http_client=imp_http,
    )
    assert imported[0]["table_name"] == "src_sp_ops_queue"
    assert imported[0]["row_count"] == 2
    q = db.execute_safe_query("SELECT title, amount FROM src_sp_ops_queue ORDER BY amount DESC")
    assert q["data"] == [{"title": "Lagos Hub", "amount": 450}, {"title": "Abuja Hub", "amount": 300}]


def test_runtime_database_connect_never_leaks_credentials() -> None:
    from infra.connectors.sql_engines import build_sql_adapter_from_params

    adapter = build_sql_adapter_from_params(
        "postgresql",
        {"host": "pg.internal", "port": "5432", "database": "ledger", "username": "ro", "password": "UltraSecretPassword!"},
    )
    summary = adapter.status_summary()
    assert "UltraSecretPassword" not in json.dumps(summary)
    assert summary["location_hint"] == "pg.internal:5432/ledger"
