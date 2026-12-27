# Data Insights Agent

Reusable, white-label conversational analytics blueprint built on the Valqora SDK (`compile_flow` + standalone MCP server + read-only SQL/warehouses + FTS5 document indexing with Tesseract OCR + editable Data Dictionary + cloud drive sync).

## Supported Data Sources
- **SQL Databases & Warehouses (read-only enforced):**
  - PostgreSQL (`VALQORA_CUSTOMER_DB_DSN=postgresql://...`)
  - SQL Server / Azure SQL (`mssql://...` or `sqlserver://...`, supports `?encrypt=true`)
  - MySQL / MariaDB (`mysql://...`)
  - BigQuery (`BIGQUERY_PROJECT_ID`, optional `BIGQUERY_DATASET`, `BIGQUERY_CREDENTIALS_JSON`, `BIGQUERY_LOCATION`)
  - Snowflake (`SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD` or `SNOWFLAKE_PRIVATE_KEY_PEM`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`)
- **File Uploads (up to 15 MiB via `/api/sources/upload`):** `.csv`, multi-sheet `.xlsx`, `.parquet` (DuckDB), `.pdf` (layout extraction + local Tesseract OCR fallback for scanned PDFs), `.docx` (headings + tables), `.md`, `.txt`, and images (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.webp`).
- **Cloud Drive Sync (`/api/connectors` & `/api/connectors/sync`):**
  - **SharePoint:** `SHAREPOINT_SITE_ID` (+ optional `SHAREPOINT_DRIVE_ID`, `SHAREPOINT_FOLDER_PATH`) + MS Graph credentials (`MS_GRAPH_ACCESS_TOKEN` or `MS_GRAPH_TENANT_ID` / `MS_GRAPH_CLIENT_ID` / `MS_GRAPH_CLIENT_SECRET`)
  - **OneDrive:** `ONEDRIVE_USER_ID` or `ONEDRIVE_ENABLED=1` (+ optional `ONEDRIVE_FOLDER_PATH`) + MS Graph credentials
  - **Google Drive:** `GDRIVE_FOLDER_ID` + (`GDRIVE_ACCESS_TOKEN`, or `GDRIVE_CLIENT_ID` / `GDRIVE_CLIENT_SECRET` / `GDRIVE_REFRESH_TOKEN`, or `GDRIVE_CREDENTIALS_JSON`) — automatically exports Google Docs → `.docx` and Google Sheets → `.xlsx`.

## Configuration
- `APP_TITLE` (default: `Data Insights`)
- `INSIGHTS_DOCS_DIR` (optional local directory of `.pdf`, `.docx`, `.md`, `.txt` files; defaults to empty `data/documents/`)
- `INSIGHTS_GLOSSARY_PATH` (optional JSON glossary file)
- `INSIGHTS_DOMAIN_DESCRIPTION` / `INSIGHTS_SYSTEM_NOTES` (optional prompt context)
- `INSIGHTS_AUTO_SYNC_CLOUD=1` (optional startup cloud drive sync)

## Local Run & Tests
```bash
cd ui && npm ci && npm run build && cd ..
VALQORA_API_KEY=dev-key APP_TITLE="Data Insights" python3 -m valqora.serve
PYTHONPATH=/path/to/valqora:. pytest tests/unit tests/integration -v
```
