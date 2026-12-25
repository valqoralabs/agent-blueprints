# Field Ticket Auditor — Specification

## 1. Purpose & Domain
**Field Ticket Auditor** is a human-in-the-loop (HITL) operational audit workbench for oilfield and industrial service billing. It deterministically reconciles vendor field tickets against contracted Master Service Agreement (MSA) rate schedules and active AFE/PO budgets before accounts payable approves vendor spend.

> Distinct from proprietary production surveillance applications; all vendor names, wells, MSA clauses, AFE/PO caps, and field tickets are synthetic demonstration data.

## 2. Mode & Architecture
- **Agent Name:** Field Ticket Auditor
- **Agent Slug:** `field-ticket-auditor`
- **Mode:** `hitl-approval` (deterministic audit findings and dispute drafting; human sign-off required to `approve`, `dispute`, or `request_revision` any ticket)
- **Data Provider:** `inbuilt` SQLite WAL (`data/state.db` or `STATE_DB_PATH` / `VALQORA_SQLITE_DB`) with external read-only `DBConnector` adapter option
- **Memory Provider:** `inbuilt` SQLite WAL (`data/checkpoints.db` or `VALQORA_MEMORY_DB`) with external Postgres `AgentCheckpointer` adapter option
- **MCP Boundary:** Standalone `mcp/server.py` (stdio + HTTP/SSE JSON-RPC 2.0) instrumented with `service="mcp-server"` OTel spans

## 3. Domain Entities
1. **MSA Rate Schedule (`msa_rates`)** — Vendor ID, MSA number, item rate code, category (`rig_crew`, `equipment_standby`, `mobilization`, `wireline`, `hauling`, `facility`), unit, contracted unit rate (`contract_rate_usd`), max allowed overtime multiplier (`max_ot_multiplier`), mobilization cap (`flat_cap_usd`), effective dates, and clause reference.
2. **AFE / PO Budget (`afe_budgets`)** — AFE ID, PO number, well/pad name, operator district, authorized budget cap (`budget_cap_usd`), prior committed spend (`prior_committed_usd`), warning threshold percentage (`warning_threshold_pct`, default `85.0`), and approver role.
3. **Vendor Field Ticket (`field_tickets` + `ticket_line_items`)** — Ticket ID, vendor, MSA number, well/pad, service date, AFE/PO ID, supervisor sign-off status, workflow status (`open`, `flagged`, `approved`, `disputed`, `revision_requested`), and line items (`line_no`, `rate_code`, `description`, `qty`, `unit`, `multiplier`, `billed_rate_usd`, `ot_preapproved`).
4. **Immutable Audit Trail (`audit_trail`)** — Append-only record of every `approve`, `dispute`, and `request_revision` transition capturing `action_id`, `ticket_id`, `previous_status`, `new_status`, `actor`, `mode`, `variance_usd`, `note`, and UTC timestamp.
5. **Dispute / Summary Drafts (`dispute_drafts`)** — Generated structured dispute letters and supervisor summaries with provenance (`deterministic` vs `llm-assisted`).

## 4. Deterministic 0-LLM Audit Rules
Every ticket produces exact line-level and ticket-level dollar receipts (`billed_usd`, `contract_usd`, `variance_usd = round(billed_usd - contract_usd, 2)`):

| Rule ID | Severity | Trigger |
| :--- | :--- | :--- |
| `RATE_OVERCHARGE` | `critical` / `warning` | Line `billed_rate_usd` exceeds contracted MSA rate (`contract_rate_usd`). Critical if line variance `>= $1,500`, else warning. |
| `UNAPPROVED_OVERTIME_MULTIPLIER` | `warning` | Line `multiplier` exceeds contracted `max_ot_multiplier` without `ot_preapproved = true`. Contracted amount caps multiplier at MSA limit. |
| `MOBILIZATION_CAP_BREACH` | `critical` | Mobilization line total (`billed_usd`) exceeds MSA `flat_cap_usd`. |
| `DUPLICATE_STANDBY_BILLING` | `critical` | Same `(vendor_id, well_name, service_date, rate_code)` for an `equipment_standby` line already billed on an earlier ticket (`evidence_ref` points to the original ticket ID). Full duplicate line amount is flagged as variance. |
| `AFE_BUDGET_BREACH` | `critical` | Cumulative AFE spend (`prior_committed_usd + sum(non-disputed tickets on AFE)`) exceeds `100%` of `budget_cap_usd`. |
| `AFE_BUDGET_WARNING` | `warning` | Cumulative AFE spend is `>= warning_threshold_pct` (`85%`) and `<= 100%` of `budget_cap_usd`. |
| `CLEAN_PASS` | `ok` | Zero line anomalies and zero AFE breach (`clean_pass = true`). |

## 5. Human-in-the-Loop Workflow & Drafting
- `approve`: Marks ticket `approved`, records actor/note/variance in `audit_trail`.
- `dispute`: Marks ticket `disputed` (requires non-empty note or generated dispute reason), records variance in `audit_trail`. Disputed tickets are excluded from active AFE cumulative exposure calculations.
- `request_revision`: Marks ticket `revision_requested` (requires non-empty note), records in `audit_trail`.
- `POST /api/draft`: Accepts `{"ticket_id": "...", "kind": "dispute" | "summary"}`. Uses `GatewayClient` when configured and falls back cleanly to deterministic structured drafts referencing exact MSA clauses, line codes, AFE utilization, and dollar variances.

## 6. Acceptance Criteria
1. All 10 synthetic field tickets load deterministically with `RATE_OVERCHARGE`, `DUPLICATE_STANDBY_BILLING`, `UNAPPROVED_OVERTIME_MULTIPLIER`, `MOBILIZATION_CAP_BREACH`, `AFE_BUDGET_BREACH`, and 4 `CLEAN_PASS` tickets.
2. Exact dollar receipts (`billed_usd`, `contract_usd`, `variance_usd`) sum consistently across lines and KPI cards.
3. Workflow decisions (`approve`, `dispute`, `request_revision`) persist in SQLite WAL across restarts and append immutable entries to `audit_trail`.
4. All UI asset and API paths are strictly relative (`./api/...`, `./ask`, Vite `base: './'`) for subpath proxy parity under `/applications/{id}/`.
5. Pre-LLM and post-LLM guardrails fail closed against credential leaks, prompt injection, and destructive SQL.
6. Automated `pytest` suite covers every anomaly rule, clean pass, drafting fallback, SQLite persistence across reload, guardrails, MCP server, and HTTP API contract.
