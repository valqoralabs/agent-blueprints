# Invoice Approval Auditor Blueprint (`invoice-approval-auditor`)

## Mission
Perform deterministic (0-LLM) **3-way matching** across vendor invoices (`data/invoices.json`), purchase orders (`data/purchase_orders.json`), and goods receipts (`data/goods_receipts.json`), quantify exact dollar variances, route high-value or non-compliant invoices to the right approver tier, and capture every decision in an immutable SQLite audit trail.

## Operational Mode & Runtime Adapters
- **Agent Mode:** `hitl-approval` (policy exceptions, rate variances, and invoices > `$2,500` require human sign-off).
- **Data Provider:** `inbuilt` SQLite WAL (`data/state.db`, overridable via `VALQORA_SQLITE_DB` or `STATE_DB_PATH`), switchable to `external` ERP/AP DB via `VALQORA_CUSTOMER_DB_DSN`.
- **Memory Provider:** `inbuilt` SQLite WAL (`data/checkpoints.db`) keyed by `thread_id`, switchable to `external` Postgres via `VALQORA_AGENT_MEMORY_DSN`.
- **MCP Boundary:** Standalone `mcp/server.py` exposing `list_records`, `get_record`, `evaluate_domain_rules`, `query_domain_sql`, and `get_runtime_status`.

## Deterministic 3-Way Audit Rules (0 LLM Calls)
1. **`RULE-DUPLICATE-INV`** — Same vendor, PO, period, and billed total detected across multiple invoices.
2. **`RULE-MISSING-PO`** — Missing or unrecognized purchase order reference.
3. **`RULE-3WAY-QTY-MISMATCH`** — Invoiced line quantity exceeds Goods Receipt (`GRN-*`) received quantity.
4. **`RULE-RATE-VARIANCE`** — Invoiced unit price deviates by more than `2.0%` from the contracted PO unit rate.
5. **`RULE-PO-CAP-EXCEEDED`** — Cumulative PO spend plus invoice exceeds the PO authorized budget cap.
6. **`RULE-CFO-THRESHOLD`** — Total invoice `>= $10,000.00` routes to CFO / VP Finance.
7. **`RULE-FINANCE-THRESHOLD`** — Total invoice `> $2,500.00` routes to Finance Manager.
8. **`RULE-AUTO-PASS`** — Clean 3-way match within rate tolerance and PO cap under `$2,500.00`.

## Approval Routing & Actions
- `approve` — Approve invoice for payment run.
- `request_revision` — Request corrected invoice from AP / vendor.
- `dispute` — Flag invoice under formal vendor dispute with structured variance memo.
- `reject` — Decline invoice payment.
- `save_draft` — Persist edited vendor dispute / review memo.

## Acceptance Criteria
- `pytest tests/unit tests/integration` passes 100% offline.
- `ui/` builds cleanly (`npm run build`) with `base: './'` and relative `./api/...` calls.
- Container runs as non-root user and answers `200 ok` on `/healthz`.
