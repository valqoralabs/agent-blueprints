# Data Insights Agent — Specification

## Purpose
White-label conversational analytics workspace unifying **structured data** (live read-only PostgreSQL + ad-hoc CSV/Excel uploads) and **unstructured documents** (PDF, DOCX, Markdown, text) behind one plain-English interface.

## Core Capabilities
1. **Hybrid Structured + Unstructured Q&A:** Read-only SQL over active tables joined with FTS5 citation search across indexed documents.
2. **Per-Response Tool Chain Transparency:** Every assistant reply exposes an ordered, collapsible list of executed tools (`tool`, `arguments`, `duration_ms`, `status`, `summary`).
3. **Editable Data Dictionary:** Auto-profiles external Postgres (`information_schema`) and local CSV/XLSX tables; preserves analyst-edited column descriptions and business aliases.
4. **Domain Packs (`INSIGHTS_DOMAIN_PACK`):**
   - `generic` (default) → Title: `Data Insights`
   - `banking` → Title: `Settlement Operations` (CBN/NIBSS/NFIU docs + live FX + NIBSS TSQ)
   - `retail_supply` → Title: `Inventory & Supply Operations` (SLA/Reorder/Cold-Chain docs + live weather)
   - `healthcare` → Title: `Claims Review` (NHIA/HMO/NAFDAC docs + live OpenFDA recall API)
5. **White-Label UI (Palantir Foundry / AIP Split-Inspector):** Crisp monochrome light/dark theme, sharp `2px` geometry, pinned right Inspector (`Tools`, `Chart`, `Citation`, `SQL`, `Dictionary`), zero platform branding.

## Security & Acceptance Criteria
- Strict read-only SQL guardrail (`SELECT`/`WITH`/`EXPLAIN` only).
- Zero secrets or private IPs in source or container image.
- Non-root container user and `/healthz` health check.
- `pytest` unit + integration suite green; Vite TypeScript production build green.
