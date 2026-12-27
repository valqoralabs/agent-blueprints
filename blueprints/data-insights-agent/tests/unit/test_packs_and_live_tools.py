"""Unit tests for domain packs, idempotent seeding, and live external MCP tools."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig, load_config
from infra.database import DatabaseAdapter
from infra.packs import PACKS, get_active_pack, get_app_title, seed_pack_documents_and_glossary
from infra.sources import DEFAULT_SEED_DOC_NAME, SourcesStore
from mcp.server import _check_openfda_recalls, _fetch_city_weather, _fetch_live_fx_rates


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


def test_pack_doc_seeding_is_idempotent(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    first = seed_pack_documents_and_glossary(store, PACKS["banking"])
    assert first["docs_indexed"] == 4
    second = seed_pack_documents_and_glossary(store, PACKS["banking"])
    assert second["docs_indexed"] == 0

    docs = [d["filename"] for d in store.list_documents()]
    assert sum(1 for f in docs if f.endswith(".pdf")) == 2
    assert sum(1 for f in docs if f.endswith(".docx")) == 2

    hits = store.search_documents("EDMS reversal deadline 24 hours", category="banking")
    assert len(hits) >= 1
    assert hits[0]["filename"] == "NIBSS_EDMS_Dispute_SLA.pdf"
    assert "Page " in hits[0]["section"]

    docx_hits = store.search_documents("goAML 24 hours XML", category="banking")
    assert len(docx_hits) >= 1
    assert docx_hits[0]["filename"] == "NFIU_goAML_STR_Playbook.docx"
    assert docx_hits[0]["section"] != "Overview"


def test_all_packs_seed_pdf_and_docx_documents(tmp_path: Path, monkeypatch) -> None:
    for pack_id in ("banking", "retail_supply", "healthcare"):
        monkeypatch.setenv("INSIGHTS_DOMAIN_PACK", pack_id)
        store = _make_store(tmp_path / pack_id)
        res = seed_pack_documents_and_glossary(store, PACKS[pack_id])
        assert res["docs_indexed"] == 4
        docs = [d["filename"] for d in store.list_documents()]
        assert sum(1 for f in docs if f.endswith(".pdf")) == 2
        assert sum(1 for f in docs if f.endswith(".docx")) == 2


def test_env_pack_and_title_override(monkeypatch) -> None:
    monkeypatch.setenv("INSIGHTS_DOMAIN_PACK", "healthcare")
    monkeypatch.delenv("APP_TITLE", raising=False)
    assert get_active_pack().id == "healthcare"
    assert get_app_title() == "Claims Review"

    monkeypatch.setenv("APP_TITLE", "Custom Ops Console")
    assert get_app_title() == "Custom Ops Console"


def test_live_external_tools_normalized_and_fail_soft() -> None:
    with patch("mcp.server._http_get_json", return_value={"rates": {"NGN": 1548.2, "USD": 1, "GBP": 0.79}, "time_last_update_utc": "Sun"}):
        fx = _fetch_live_fx_rates("USD")
    assert fx["status"] == "SUCCESS"
    assert fx["rates"]["NGN"] == 1548.2

    with patch("mcp.server._http_get_json", return_value={"current": {"temperature_2m": 29.1, "precipitation": 3.5, "wind_speed_10m": 12.0}}):
        wx = _fetch_city_weather("Lagos")
    assert wx["status"] == "SUCCESS"
    assert wx["city"] == "Lagos"
    assert "+24h" in wx["advisory"]

    not_found = urllib.error.HTTPError("https://api.fda.gov", 404, "Not Found", {}, io.BytesIO(b"{}"))
    with patch("mcp.server._http_get_json", side_effect=not_found):
        fda_empty = _check_openfda_recalls("insulin glargine")
    assert fda_empty["status"] == "SUCCESS"
    assert fda_empty["active_recalls_count"] == 0

    with patch("mcp.server._http_get_json", return_value={"results": [{"recall_number": "D-001", "status": "Ongoing", "classification": "Class II", "reason_for_recall": "Label error", "recalling_firm": "Acme", "report_date": "20261201"}]}):
        fda_hit = _check_openfda_recalls("metformin")
    assert fda_hit["status"] == "SUCCESS"
    assert fda_hit["active_recalls_count"] == 1
    assert fda_hit["notices"][0]["recall_number"] == "D-001"


def test_external_dsn_auto_detects_provider(monkeypatch) -> None:
    monkeypatch.delenv("VALQORA_DATA_PROVIDER", raising=False)
    monkeypatch.setenv("VALQORA_CUSTOMER_DB_DSN", "postgresql://ro:pw@db.example:5432/demo_banking")
    cfg = load_config()
    assert cfg.data.provider == "external"

    monkeypatch.setenv("VALQORA_DATA_PROVIDER", "inbuilt")
    cfg_override = load_config()
    assert cfg_override.data.provider == "inbuilt"


def test_external_list_records_and_get_record_fail_soft(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VALQORA_CUSTOMER_DB_DSN", "postgresql://ro:pw@db.example:5432/demo_banking")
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


def test_pack_skips_generic_seed_doc(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("INSIGHTS_DOMAIN_PACK", "banking")
    store = _make_store(tmp_path)
    docs_before = [d["filename"] for d in store.list_sources()["documents"]]
    assert DEFAULT_SEED_DOC_NAME not in docs_before
    seeded = seed_pack_documents_and_glossary(store, PACKS["banking"])
    assert seeded["docs_indexed"] == 4
    docs_after = [d["filename"] for d in store.list_sources()["documents"]]
    assert DEFAULT_SEED_DOC_NAME not in docs_after
    assert len(docs_after) == 4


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
        {"branch": "Ikeja", "on_hand": 120, "reorder_point": 80},
        {"branch": "Wuse II", "on_hand": 60, "reorder_point": 70},
    ]
    ch_comp = _infer_chart_from_rows("Inventory", ["branch", "on_hand", "reorder_point"], comparable)
    assert ch_comp is not None
    assert ch_comp["y_keys"] == ["on_hand", "reorder_point"]


def test_external_profile_omits_empty_inbuilt_tables(tmp_path: Path) -> None:
    class FakeExt:
        def execute_safe_query(self, query, params=None, max_rows=None):
            q = query.lower()
            if "information_schema.tables" in q:
                return {"status": "SUCCESS", "data": [{"table_name": "transactions_nip_pos"}]}
            if "information_schema.columns" in q:
                return {
                    "status": "SUCCESS",
                    "data": [
                        {"table_name": "transactions_nip_pos", "column_name": "tx_ref", "data_type": "text"},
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
    assert "transactions_nip_pos" in names
    assert "src_uploads" in names
    assert "records" not in names
    assert "trend_metrics" not in names
