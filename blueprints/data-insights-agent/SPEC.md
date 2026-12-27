# Data Insights Agent — Specification

## Purpose
Generic, white-label conversational analytics workspace unifying **structured data** (live read-only PostgreSQL, SQL Server / Azure SQL, MySQL, Snowflake, BigQuery + ad-hoc CSV, Excel, and Parquet uploads) and **unstructured documents** (PDF with local Tesseract OCR fallback for scanned pages, DOCX with headings and tables, Markdown, text, and image OCR) plus **cloud drive sync** (SharePoint, OneDrive, Google Drive).

## Core Capabilities
1. **Multi-Engine Read-Only SQL & Warehouses:** Auto-detects `postgresql`, `mssql` (SQL Server / Azure SQL), `mysql`, `snowflake`, and `bigquery` from `VALQORA_CUSTOMER_DB_DSN`, `VALQORA_DATA_ENGINE`, or warehouse env vars. Enforces `SELECT`/`WITH`/`EXPLAIN`-only guardrail and dialect-specific SQL prompts.
2. **Multi-Format Uploads & Local OCR:** Supports `.csv`, multi-sheet `.xlsx`, `.parquet` (via DuckDB), `.pdf` (layout mode + `Page N` citations + automatic Tesseract OCR fallback when a page has <20 chars of selectable text), `.docx` (Word headings + `<w:tbl>` tables), `.md`, `.txt`, and images (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.webp`).
3. **Cloud Drive Sync (`GET /api/connectors`, `POST /api/connectors/sync`):** Syncs SharePoint, OneDrive, and Google Drive (exporting Google Docs → `.docx` and Google Sheets → `.xlsx`) with credentials injected via Studio Secrets.
4. **Per-Response Tool Trace:** Every assistant reply displays a quiet, collapsed `Tools` toggle by default; clicking expands the ordered trace.
5. **Editable Data Dictionary:** Auto-profiles external tables and local uploads; preserves analyst-edited column descriptions and aliases.
6. **White-Label UI (Split-Inspector):** Crisp monochrome light/dark theme, sharp `2px` geometry, pinned right Inspector (`Tools`, `Chart`, `Citation`, `SQL`, `Dictionary`), zero platform branding.

## Security & Acceptance Criteria
- Strict read-only SQL guardrail across every engine.
- Zero secrets, private IPs, or proprietary/demo documents committed in source.
- Non-root container user, local `tesseract-ocr`, and `/healthz` health check.
- `pytest` unit + integration suite green; Vite TypeScript production build green.
