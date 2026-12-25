# Field Ticket Auditor

A self-contained Valqora Agent Blueprint for auditing oilfield and industrial vendor field tickets against contracted Master Service Agreement (MSA) rate schedules and active AFE/PO budget caps.

## Key Capabilities

- **Deterministic 0-LLM Audit Engine (`agent/domain/rules.py`):**
  - Line-by-line rate matching against MSA schedules (`RATE_OVERCHARGE`)
  - Mobilization flat-cap enforcement (`MOBILIZATION_CAP_BREACH`)
  - Unapproved overtime multiplier detection (`UNAPPROVED_OVERTIME_MULTIPLIER`)
  - Duplicate equipment standby detection across `(vendor, well, date, rate_code)` (`DUPLICATE_STANDBY_BILLING`)
  - Cumulative AFE/PO budget utilization tracking (`AFE_BUDGET_WARNING` at >=85%, `AFE_BUDGET_BREACH` at >100%)
  - Exact dollar receipts (`billed_usd`, `contract_usd`, `variance_usd`) per line and ticket
- **Dispute Letter & Supervisor Summary Drafting (`agent/domain/drafting.py`):**
  - Uses the Valqora inference gateway (`Qwen/Qwen3.8-27B`) when configured
  - Gracefully falls back to deterministic, clause-cited dispute letters and supervisor summaries when no LLM key is set
- **Durable SQLite Persistence (`infra/database.py`):**
  - Uses `STATE_DB_PATH`, then `VALQORA_SQLITE_DB`, then `data/state.db` in WAL mode
  - Supports human-in-the-loop actions (`approve`, `dispute`, `request_revision`) with an immutable `audit_trail`
- **Operational Workbench UI (`ui/`):**
  - React 18 + Vite + TypeScript + Tailwind light/slate workbench
  - KPI strip (`Total Billed`, `Flagged Variance`, `Pending Sign-Off`, `Clean Pass Rate`)
  - Filterable ticket queue + line-by-line contract-vs-billed detail inspector with evidence badges, AFE utilization bar, dispute drafting, and immutable audit trail
  - All API and asset paths are relative (`./api/...`, Vite `base: './'`) for subpath proxy parity (`/applications/{id}/`)
- **Standalone MCP Boundary (`mcp/server.py`):**
  - JSON-RPC 2.0 server supporting stdio and HTTP/SSE transports with `service="mcp-server"` OpenTelemetry spans

## Synthetic Demo Dataset (`data/`)

- `data/msa_rate_sheet.json` — 4 synthetic service vendors and contracted MSA rate items
- `data/afe_budgets.json` — 4 active AFE/PO budgets tied to synthetic wells
- `data/field_tickets.json` — 10 realistic field tickets (6 containing deliberate auditable anomalies, 4 clean auto-pass tickets)

## Quickstart

### Run Tests & Build UI

```bash
# Build frontend production bundle (Node 22+)
cd ui && npm install && npm run build && cd ..

# Run unit and integration test suites
PYTHONPATH=. pytest tests/unit tests/integration -v
```

### Run Locally with `valqora.serve`

```bash
VALQORA_ENTRYPOINT=agent.py:app \
VALQORA_API_KEY=dev-local-key \
VALQORA_PORT=8080 \
STATE_DB_PATH=data/state.db \
python3 -m valqora.serve
```

### Docker Build & Run

```bash
docker build -t field-ticket-auditor:local .
docker run --rm -p 8080:8080 \
  -e VALQORA_API_KEY=replace-with-runtime-key \
  -e STATE_DB_PATH=/app/data/state.db \
  field-ticket-auditor:local
```

Verify health:

```bash
curl -fsS http://127.0.0.1:8080/healthz
```

## License

Apache-2.0 — Copyright 2026 Valqora Technologies Limited.
