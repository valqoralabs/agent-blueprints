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
                '<w:body><w:p><w:r><w:t>Standard maintenance bulletin for turbine overhaul interval.</w:t></w:r></w:p></w:body>'
                '</w:document>'
            ),
        )
    meta = store.ingest_document("bulletin.docx", buf.getvalue(), category="maintenance")
    assert meta["chunk_count"] == 1
    hits = store.search_documents("turbine overhaul")
    assert any(h["filename"] == "bulletin.docx" for h in hits)

    with pytest.raises(ValueError, match="Unsupported"):
        store.ingest_document("payload.exe", b"mz", category="bad")
