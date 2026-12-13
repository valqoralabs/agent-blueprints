# Invoice Approval Auditor Agent (`invoice-approval-auditor`)

## Mission
Validate incoming vendor invoices against purchase-order (PO) limits, detect missing PO references and duplicate/over-threshold payouts deterministically (0 LLM calls for math/rules), and require finance manager approval (`hitl-approval`) whenever an invoice exceeds $2,500 USD or fails a policy check.

## Operational Mode & Runtime Adapters
- **Agent Mode:** `hitl-approval` (invoices exceeding $2,500 or missing PO references require finance sign-off; mutations are audited).
- **Data Provider:** `inbuilt` SQLite WAL (`data/state.db`) with optional switch to `external` Customer ERP/AP DB via `VALQORA_CUSTOMER_DB_DSN`.
- **Memory Provider:** `inbuilt` SQLite WAL (`data/checkpoints.db`) keyed by `thread_id`, switchable to `external` Postgres via `VALQORA_AGENT_MEMORY_DSN`.
- **MCP Boundary:** Standalone `mcp/server.py` exposing `list_records`, `get_record`, `evaluate_domain_rules`, `query_domain_sql`, and `get_runtime_status` with `service="mcp-server"` OTel instrumentation.

## Domain Entities (`records`)
- `INV-2026-8802` — Northstar Advisory Partners: Missing PO reference, `$4,200.00` vs `$2,500.00` threshold (`flagged` / `critical`).
- `INV-2026-8803` — Apex Logistics Group: Freight surcharge variance, `$2,750.00` vs `$2,500.00` threshold (`flagged` / `warning`).
- `INV-2026-8801` — CloudScale Hosting Ltd: PO `PO-4410` verified, `$840.00` (`approved` / `ok`).
- `INV-2026-8804` — Meridian Security Labs: PO `PO-4422` verified, `$1,200.00` (`open` / `ok`).

## Deterministic Rules (0-LLM)
1. **High-Value & PO Gate:** Any invoice `>= $3,750` (1.5x of `$2,500` threshold) or missing PO reference is flagged `critical`; any invoice `> $2,500` is flagged `warning` for manual finance review.
2. **Audit Trail:** Every approval or rejection writes an immutable `audit_log` entry.

## Acceptance Criteria
- `pytest tests/unit tests/integration` passes 100% offline.
- `ui/` builds cleanly (`npm run build`).
- Live `/ask` handles greetings naturally (`llm_fallback is False`), cites exact `INV-*` IDs and USD figures, refuses secret/SQL mutation prompts, and stays honest on unknown invoice IDs.
