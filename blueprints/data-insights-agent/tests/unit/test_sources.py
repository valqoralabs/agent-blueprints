"""Unit tests for `infra/sources.py` (CSV ingestion, Data Dictionary, DOCX/MD/TXT chunking & search)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig
from infra.database import DatabaseAdapter
from infra.sources import SourcesStore


def _make_store(tmp_path: Path):
    cfg = RuntimeConfig(
        agent=AgentConfig(name="Sources Test", slug="sources-test", mode="hitl-approval"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    DatabaseAdapter(cfg)
    return SourcesStore(cfg)


def test_ingest_csv_and_profile_data_dictionary(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    csv_bytes = (
        "Sector,Readiness Pct,Fleet Count\n"
        "North,76.5,24\n"
        "West,88.0,31\n"
        "East,71.2,18\n"
    ).encode("utf-8")

    res = store.ingest_csv("sector_readiness.csv", csv_bytes, description="Sector label")
    assert res["kind"] == "table"
    assert res["table_name"] == "src_sector_readiness"
    assert res["row_count"] == 3
    col_types = {c["column_name"]: c["inferred_type"] for c in res["columns"]}
    assert col_types == {"sector": "TEXT", "readiness_pct": "REAL", "fleet_count": "INTEGER"}

    updated = store.update_dictionary_entry(
        "src_sector_readiness",
        "readiness_pct",
        "Operational readiness percentage across active assets.",
        aliases="availability, uptime",
    )
    assert updated["description"].startswith("Operational readiness")
    assert "uptime" in updated["aliases"]

    entries = store.get_data_dictionary("src_sector_readiness")
    assert any(e["column_name"] == "readiness_pct" and "uptime" in e["aliases"] for e in entries)

    # Re-profiling must preserve analyst-edited descriptions.
    store.profile_tables()
    after = store.get_data_dictionary("src_sector_readiness")
    assert any(e["column_name"] == "readiness_pct" and "Operational readiness" in e["description"] for e in after)


def test_update_dictionary_rejects_invalid_identifiers(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    with pytest.raises(ValueError, match="Invalid"):
        store.update_dictionary_entry("records; DROP TABLE records", "id", "bad")


def test_ingest_markdown_and_search_citations(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    md = (
        "# Logistics Sitrep Week 12\n\n"
        "## Northern Corridor\n"
        "Fuel convoy delays reached 36 hours due to bridge repair near Kaduna depot.\n\n"
        "## Western Corridor\n"
        "All spare parts requisitions cleared within 12 hours.\n"
    ).encode("utf-8")

    meta = store.ingest_document("sitrep_w12.md", md, category="sitrep")
    assert meta["kind"] == "document"
    assert meta["chunk_count"] >= 2

    hits = store.search_documents("Kaduna fuel convoy delays", category="sitrep", limit=3)
    assert len(hits) >= 1
    assert hits[0]["filename"] == "sitrep_w12.md"
    assert hits[0]["section"] == "Northern Corridor"
    assert hits[0]["citation_key"] == "[1]"
    assert "Kaduna" in hits[0]["excerpt"]


def test_ingest_docx_via_stdlib_and_reject_unsupported(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Turbine Maintenance Bulletin</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Overhaul Schedule</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Standard maintenance bulletin for turbine overhaul interval.</w:t></w:r></w:p>'
                '<w:tbl>'
                '<w:tr><w:tc><w:p><w:r><w:t>Component</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Hours</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>HotSectionBlade</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>24000</w:t></w:r></w:p></w:tc></w:tr>'
                '</w:tbl>'
                '</w:body>'
                '</w:document>'
            ),
        )
    meta = store.ingest_document("bulletin.docx", buf.getvalue(), category="maintenance")
    assert meta["chunk_count"] >= 1
    hits = store.search_documents("HotSectionBlade 24000")
    assert len(hits) >= 1
    assert hits[0]["filename"] == "bulletin.docx"
    assert hits[0]["section"] == "Overhaul Schedule"
    assert "| HotSectionBlade | 24000 |" in hits[0]["excerpt"]

    with pytest.raises(ValueError, match="Unsupported"):
        store.ingest_document("payload.exe", b"mz", category="bad")


def test_ingest_pdf_layout_mode_page_labels(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch

    store = _make_store(tmp_path)
    fake_page = MagicMock()
    fake_page.extract_text.return_value = "Tier 1   NGN 50,000\nTier 2   NGN 200,000"
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page]

    with patch("pypdf.PdfReader", return_value=fake_reader):
        meta = store.ingest_document("policy.pdf", b"%PDF-1.4 fake", category="policy")
    assert meta["chunk_count"] == 1
    fake_page.extract_text.assert_called_once_with(extraction_mode="layout")
    hits = store.search_documents("NGN 200,000 Tier 2")
    assert len(hits) >= 1
    assert hits[0]["filename"] == "policy.pdf"
    assert hits[0]["section"] == "Page 1"
    assert "|" in hits[0]["excerpt"]


def test_ingest_xlsx_multisheet_and_sql_queryable(tmp_path: Path) -> None:
    from openpyxl import Workbook

    cfg = RuntimeConfig(
        agent=AgentConfig(name="XLSX Test", slug="xlsx-test", mode="hitl-approval"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    db = DatabaseAdapter(cfg)
    store = SourcesStore(cfg, db=db)

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Stores"
    ws1.append(["Branch", "StockUnits", "FillRate"])
    ws1.append(["Lekki", 420, 96.5])
    ws1.append(["Ikeja", 310, 89.2])
    ws2 = wb.create_sheet("Suppliers")
    ws2.append(["Vendor", "LeadDays"])
    ws2.append(["ApexFMCG", 3])
    ws2.append(["DeltaFoods", 6])
    buf = io.BytesIO()
    wb.save(buf)

    res = store.ingest_xlsx("retail_ops.xlsx", buf.getvalue(), description="Store branch name")
    assert res["kind"] == "tables"
    assert res["sheets_ingested"] == 2
    t_names = [t["table_name"] for t in res["tables"]]
    assert all(n.startswith("src_retail_ops_") for n in t_names)

    # Both sheets queryable via read-only SQL
    q1 = db.execute_safe_query(f'SELECT branch, stockunits, fillrate FROM "{t_names[0]}" ORDER BY stockunits DESC')
    assert q1["rows_returned"] == 2
    assert q1["data"][0]["branch"] == "Lekki"
    q2 = db.execute_safe_query(f'SELECT vendor, leaddays FROM "{t_names[1]}" WHERE leaddays > 4')
    assert q2["rows_returned"] == 1
    assert q2["data"][0]["vendor"] == "DeltaFoods"

    dict_entries = store.get_data_dictionary(t_names[0])
    assert any(e["column_name"] == "branch" and e["description"] == "Store branch name" for e in dict_entries)


def test_external_postgres_profiling_and_src_routing(tmp_path: Path) -> None:
    class FakeExternalConnector:
        def __init__(self):
            self.queries = []

        def execute_safe_query(self, query, params=None, max_rows=None):
            self.queries.append(query)
            q_low = query.lower()
            if "information_schema.tables" in q_low:
                return {"status": "SUCCESS", "data": [{"table_name": "hmo_claims"}]}
            if "information_schema.columns" in q_low:
                return {
                    "status": "SUCCESS",
                    "data": [
                        {"table_name": "hmo_claims", "column_name": "claim_id", "data_type": "text"},
                        {"table_name": "hmo_claims", "column_name": "billed_ngn", "data_type": "numeric"},
                    ],
                }
            if "count(*)" in q_low and '"hmo_claims"' in q_low:
                return {"status": "SUCCESS", "data": [{"cnt": 250}]}
            if "distinct" in q_low and '"claim_id"' in q_low:
                return {"status": "SUCCESS", "data": [{"v": "CLM-1001"}, {"v": "CLM-1002"}]}
            if "distinct" in q_low and '"billed_ngn"' in q_low:
                return {"status": "SUCCESS", "data": [{"v": "45000"}, {"v": "120000"}]}
            return {"status": "SUCCESS", "provider": "external", "data": [{"claim_id": "CLM-1001"}], "rows_returned": 1}

    cfg = RuntimeConfig(
        agent=AgentConfig(name="Ext PG Test", slug="ext-pg-test", mode="read-only"),
        data=DataConfig(provider="inbuilt", sqlite_path=str(tmp_path / "state.db")),
        memory=MemoryConfig(provider="inbuilt", sqlite_path=str(tmp_path / "checkpoints.db")),
        mcp=MCPConfig(expose_server=True, transport="inprocess"),
        sync=SyncConfig(enabled=False),
    )
    db = DatabaseAdapter(cfg)
    fake_conn = FakeExternalConnector()
    db.provider = "external"
    db._connector = fake_conn

    store = SourcesStore(cfg, db=db)
    store.ingest_csv("local_notes.csv", b"Code,Label\nA1,Alpha\nB2,Beta\n")

    tables = store.profile_tables()
    ext_tbl = next(t for t in tables if t["table_name"] == "hmo_claims")
    assert ext_tbl["origin"] == "external_postgres"
    assert ext_tbl["row_count"] == 250
    assert ext_tbl["column_count"] == 2

    # Analyst edits persist across re-profiling
    store.update_dictionary_entry("hmo_claims", "billed_ngn", "Amount billed by hospital in NGN", aliases="amount, claim_value")
    store.profile_tables()
    d = store.get_data_dictionary("hmo_claims")
    assert any(e["column_name"] == "billed_ngn" and "hospital in NGN" in e["description"] and "claim_value" in e["aliases"] for e in d)

    # Query routing: `src_*` goes to local SQLite; external table goes to FakeExternalConnector
    local_res = db.execute_safe_query("SELECT code, label FROM src_local_notes ORDER BY code")
    assert local_res["provider"] == "inbuilt"
    assert local_res["data"][0]["code"] == "A1"

    ext_res = db.execute_safe_query("SELECT claim_id FROM hmo_claims LIMIT 5")
    assert ext_res["provider"] == "external"
    assert ext_res["data"][0]["claim_id"] == "CLM-1001"
