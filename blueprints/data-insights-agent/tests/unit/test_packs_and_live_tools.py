"""Unit tests for domain packs, idempotent seeding, and live external MCP tools."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch

from infra.config import AgentConfig, DataConfig, MCPConfig, MemoryConfig, RuntimeConfig, SyncConfig
from infra.database import DatabaseAdapter
from infra.packs import PACKS, get_active_pack, get_app_title, seed_pack_documents_and_glossary
from infra.sources import SourcesStore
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

    hits = store.search_documents("EDMS reversal deadline 24 hours", category="banking")
    assert len(hits) >= 1
    assert hits[0]["filename"] == "nibss_edms_dispute_sla.md"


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
