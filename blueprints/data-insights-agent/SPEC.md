# Data Insights Agent — Specification

## Purpose
Generic, white-label conversational analytics workspace unifying **structured data** (live read-only PostgreSQL + ad-hoc CSV/Excel uploads) and **unstructured documents** (PDF, DOCX, Markdown, text) behind one plain-English interface.

## Core Capabilities
1. **Hybrid Structured + Unstructured Q&A:** Read-only SQL over active tables joined with FTS5 citation search across uploaded or configured documents.
2. **Per-Response Tool Chain Transparency:** Every assistant reply displays a quiet, collapsed `Tools` toggle by default; clicking expands the ordered trace (`tool`, `arguments`, `duration_ms`, `status`, `summary`).
3. **Editable Data Dictionary:** Auto-profiles external Postgres (`information_schema`) and local CSV/XLSX tables; supports optional JSON glossary pre-seeding (`INSIGHTS_GLOSSARY_PATH`) without overwriting analyst edits.
4. **Runtime Configuration (Zero Bundled Demo Docs):**
   - `APP_TITLE` (default: `Data Insights`)
   - `VALQORA_CUSTOMER_DB_DSN` (auto-selects external read-only PostgreSQL provider)
   - `INSIGHTS_DOCS_DIR` (optional directory of `.pdf`, `.docx`, `.md`, `.txt` files indexed idempotently at startup; defaults to empty `data/documents/`)
   - `INSIGHTS_GLOSSARY_PATH` (optional JSON file of `{table_name, column_name, description, aliases}` entries)
   - `INSIGHTS_DOMAIN_DESCRIPTION` / `INSIGHTS_SYSTEM_NOTES` (optional prompt context)
5. **White-Label UI (Split-Inspector):** Crisp monochrome light/dark theme, sharp `2px` geometry, pinned right Inspector (`Tools`, `Chart`, `Citation`, `SQL`, `Dictionary`), zero platform branding.

## Security & Acceptance Criteria
- Strict read-only SQL guardrail (`SELECT`/`WITH`/`EXPLAIN` only).
- Zero secrets, private IPs, or proprietary/demo documents committed in source.
- Non-root container user and `/healthz` health check.
- `pytest` unit + integration suite green; Vite TypeScript production build green.
