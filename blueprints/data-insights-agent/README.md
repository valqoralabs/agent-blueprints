# Data Insights Agent

Reusable, white-label conversational analytics blueprint built on the Valqora SDK (`compile_flow` + standalone MCP server + read-only SQL + FTS5 document indexing + editable Data Dictionary).

## Features
- **Unified structured + unstructured answers** with inline citations, sortable CSV-exportable tables, and monochrome SVG charts.
- **Minimal collapsed `Tools` toggle** on every response — expands on click to show exact tool calls, arguments, latency, and status.
- **Multi-format document & data ingestion** (`.csv`, multi-sheet `.xlsx`, `.pdf` layout mode with `Page N` labels, `.docx` with Word headings and tables, `.md`, `.txt`) up to 15 MiB via `/api/sources/upload`.
- **Generic & environment-configured** — bring your own database (`VALQORA_CUSTOMER_DB_DSN`), document folder (`INSIGHTS_DOCS_DIR`), optional glossary (`INSIGHTS_GLOSSARY_PATH`), title (`APP_TITLE`), and prompt notes (`INSIGHTS_SYSTEM_NOTES`). Zero industry-specific demo files bundled.
- **8 core read-only MCP tools** (`list_records`, `get_record`, `evaluate_domain_rules`, `query_domain_sql`, `get_runtime_status`, `list_data_sources`, `get_data_dictionary`, `search_documents`).

## Local Run
```bash
cd ui && npm ci && npm run build && cd ..
VALQORA_API_KEY=dev-key APP_TITLE="Data Insights" python3 -m valqora.serve
```

## Tests
```bash
PYTHONPATH=/path/to/valqora:. pytest tests/unit tests/integration -v
```
