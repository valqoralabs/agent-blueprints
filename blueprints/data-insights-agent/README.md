# Data Insights Agent

Reusable, white-label conversational analytics blueprint built on the Valqora SDK (`compile_flow` + standalone MCP server + read-only SQL + FTS5 document indexing + editable Data Dictionary).

## Features
- **Unified structured + unstructured answers** with inline citations, sortable CSV-exportable tables, and monochrome SVG charts.
- **Inspectable Tool Chain** on every response showing exact tool calls, arguments, latency, and status.
- **Multi-format uploads** (`.csv`, multi-sheet `.xlsx`, `.pdf`, `.docx`, `.md`, `.txt`) up to 15 MiB via `/api/sources/upload`.
- **Selectable domain packs** via `INSIGHTS_DOMAIN_PACK` (`generic`, `banking`, `retail_supply`, `healthcare`) and optional `APP_TITLE` override.
- **Live external MCP tools** (`fetch_live_fx_rates`, `query_nibss_tsq`, `fetch_city_weather`, `check_openfda_recalls`).

## Local Run
```bash
cd ui && npm ci && npm run build && cd ..
VALQORA_API_KEY=dev-key INSIGHTS_DOMAIN_PACK=banking python3 -m valqora.serve
```

## Tests
```bash
PYTHONPATH=/path/to/valqora:. pytest tests/unit tests/integration -v
```
