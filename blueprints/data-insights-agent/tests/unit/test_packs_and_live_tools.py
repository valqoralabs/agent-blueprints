"""Unit tests for external doc/glossary seeding, env config, chart scaling, and external Postgres hygiene."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig, load_config
from infra.database import DatabaseAdapter
from infra.packs import get_active_pack, get_app_title, seed_pack_documents_and_glossary
from infra.sources import DEFAULT_SEED_DOC_NAME, SourcesStore


def _make_store(tmp_path: Path):
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    DatabaseAdapter(cfg)
    return SourcesStore(cfg)


def _sample_docx_bytes(heading: str, body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body>"
                f'<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>{heading}</w:t></w:r></w:p>'
                f"<w:p><w:r><w:t>{body}</w:t></w:r></w:p>"
                "</w:body></w:document>"
            ),
        )
    return buf.getvalue()


def test_external_docs_dir_seeding_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    docs_dir = tmp_path / "custom_docs"
    docs_dir.mkdir()
    (docs_dir / "SLA_Policy.docx").write_bytes(
        _sample_docx_bytes("Section 3.2 — Reversal Deadlines", "Transfers must settle within 24 hours.")
    )
    (docs_dir / "Tariff_Schedule.pdf").write_bytes(b"%PDF-1.4 fake")

    monkeypatch.setenv("INSIGHTS_DOCS_DIR", str(docs_dir))
    fake_page = MagicMock()
    fake_page.extract_text.return_value = "Tier 1   50,000\nTier 2   200,000"
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page]

    with patch("pypdf.PdfReader", return_value=fake_reader):
        store = _make_store(tmp_path / "db")
        first = seed_pack_documents_and_glossary(store, docs_dir=str(docs_dir))
        assert first["docs_indexed"] == 2
        second = seed_pack_documents_and_glossary(store, docs_dir=str(docs_dir))
        assert second["docs_indexed"] == 0

    docs = [d["filename"] for d in store.list_documents()]
    assert "SLA_Policy.docx" in docs
    assert "Tariff_Schedule.pdf" in docs
    assert DEFAULT_SEED_DOC_NAME not in docs

    docx_hits = store.search_documents("settle within 24 hours")
    assert docx_hits[0]["filename"] == "SLA_Policy.docx"
    assert docx_hits[0]["section"] == "Section 3.2 — Reversal Deadlines"

    pdf_hits = store.search_documents("Tier 2 200,000")
    assert pdf_hits[0]["filename"] == "Tariff_Schedule.pdf"
    assert pdf_hits[0]["section"] == "Page 1"


def test_optional_glossary_json_seeds_blank_entries_only(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    store.update_dictionary_entry("records", "title", "Analyst custom description", aliases="name")

    glossary_file = tmp_path / "glossary.json"
    glossary_file.write_text(
        json.dumps(
            [
                {"table_name": "records", "column_name": "title", "description": "Should NOT overwrite", "aliases": "bad"},
                {"table_name": "records", "column_name": "category", "description": "Operational domain bucket", "aliases": "group, dept"},
            ]
        ),
        encoding="utf-8",
    )
    res = seed_pack_documents_and_glossary(store, docs_dir=str(tmp_path / "empty_docs"), glossary_path=str(glossary_file))
    assert res["glossary_seeded"] == 1

    entries = {(e["table_name"], e["column_name"]): e for e in store.get_data_dictionary("records")}
    assert entries[("records", "title")]["description"] == "Analyst custom description"
    assert entries[("records", "category")]["description"] == "Operational domain bucket"
    assert "group" in entries[("records", "category")]["aliases"]


def test_app_title_and_profile_env_overrides(monkeypatch) -> None:
    monkeypatch.delenv("APP_TITLE", raising=False)
    monkeypatch.delenv("INSIGHTS_DOMAIN_DESCRIPTION", raising=False)
    monkeypatch.delenv("INSIGHTS_SYSTEM_NOTES", raising=False)
    assert get_app_title() == "Data Insights"
    assert get_active_pack().id == "generic"

    monkeypatch.setenv("APP_TITLE", "Operations Console")
    monkeypatch.setenv("INSIGHTS_DOMAIN_DESCRIPTION", "Enterprise data assistant.")
    monkeypatch.setenv("INSIGHTS_SYSTEM_NOTES", "Always report values in USD.")
    assert get_app_title() == "Operations Console"
    pack = get_active_pack()
    assert pack.description == "Enterprise data assistant."
    assert pack.extra_rules == "Always report values in USD."


def test_external_dsn_auto_detects_provider(monkeypatch) -> None:
    monkeypatch.delenv("VALQORA_DATA_PROVIDER", raising=False)
    monkeypatch.setenv("VALQORA_CUSTOMER_DB_DSN", "postgresql://ro:pw@db.example:5432/analytics")
    cfg = load_config()
    assert cfg.data.provider == "external"

    monkeypatch.setenv("VALQORA_DATA_PROVIDER", "inbuilt")
    cfg_override = load_config()
    assert cfg_override.data.provider == "inbuilt"


def test_external_list_records_and_get_record_fail_soft(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VALQORA_CUSTOMER_DB_DSN", "postgresql://ro:pw@db.example:5432/analytics")
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(provider="external", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    adapter = DatabaseAdapter(cfg)
    assert adapter._connector is not None
    with patch.object(adapter._connector, "execute_safe_query", side_effect=RuntimeError('relation "records" does not exist')):
        assert adapter.list_records(limit=10) == []
        assert adapter.get_record("REC-1") is None


def test_infer_chart_from_rows_avoids_multi_scale_mismatch() -> None:
    from agent.app import _infer_chart_from_rows

    skewed = [
        {"switch_name": "NIBSS", "tx_count": 84, "total_amount_ngn": 25681532.35},
        {"switch_name": "Interswitch", "tx_count": 20, "total_amount_ngn": 8625114.08},
    ]
    ch_skewed = _infer_chart_from_rows("By Switch", ["switch_name", "tx_count", "total_amount_ngn"], skewed)
    assert ch_skewed is not None
    assert ch_skewed["y_keys"] == ["total_amount_ngn"]

    comparable = [
        {"branch": "North", "on_hand": 120, "reorder_point": 80},
        {"branch": "South", "on_hand": 60, "reorder_point": 70},
    ]
    ch_comp = _infer_chart_from_rows("Inventory", ["branch", "on_hand", "reorder_point"], comparable)
    assert ch_comp is not None
    assert ch_comp["y_keys"] == ["on_hand", "reorder_point"]


def test_external_profile_omits_empty_inbuilt_tables(tmp_path: Path) -> None:
    class FakeExt:
        def execute_safe_query(self, query, params=None, max_rows=None):
            q = query.lower()
            if "information_schema.tables" in q:
                return {"status": "SUCCESS", "data": [{"table_name": "transactions"}]}
            if "information_schema.columns" in q:
                return {
                    "status": "SUCCESS",
                    "data": [
                        {"table_name": "transactions", "column_name": "tx_ref", "data_type": "text"},
                    ],
                }
            if "count(*)" in q:
                return {"status": "SUCCESS", "data": [{"cnt": 10}]}
            return {"status": "SUCCESS", "data": [{"tx_ref": "TX-1"}]}

    cfg = RuntimeConfig(
        agent=AgentConfig(name="Data Insights", slug="data-insights-agent", mode="read-only"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    db = DatabaseAdapter(cfg)
    db.provider = "external"
    db._connector = FakeExt()
    store = SourcesStore(cfg, db=db)
    store.ingest_csv("uploads.csv", b"code,val\nA,1\n")

    tables = store.profile_tables()
    names = [t["table_name"] for t in tables]
    assert "transactions" in names
    assert "src_uploads" in names
    assert "records" not in names
    assert "trend_metrics" not in names


def test_invoke_binds_thread_id_from_ui_context() -> None:
    import importlib
    import sys

    importlib.import_module("agent.app")
    app_mod = sys.modules["agent.app"]

    captured: dict = {}

    def fake_orig_invoke(state, config=None):
        captured["state"] = dict(state)
        captured["config"] = config
        return {"response": "ok", "final_output": "ok", "llm_fallback": False, "thread_id": state.get("thread_id")}

    with patch.object(app_mod, "_orig_invoke", side_effect=fake_orig_invoke):
        res = app_mod.invoke({"user_prompt": "hello", "ui_context": {"thread_id": "thr-ctx-1"}})
    assert res["thread_id"] == "thr-ctx-1"
    assert captured["state"]["thread_id"] == "thr-ctx-1"
    assert captured["config"]["configurable"]["thread_id"] == "thr-ctx-1"
