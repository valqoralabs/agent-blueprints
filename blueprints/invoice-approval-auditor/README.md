# Invoice Approval Auditor Blueprint

A self-contained, production-ready **3-Way PO & AP Invoice Audit Workbench** built for [Valqora Studio](https://build.valqoralabs.com).

## What's Included
- **3-Way Matching Engine (`agent/domain/rules.py`):** Deterministic (0-LLM) comparison of vendor invoices vs. Purchase Orders and Goods Receipts (`GRN-*`), computing exact line-level `billed_usd`, `expected_usd`, and `variance_usd`.
- **Anomaly Detection:** Missing PO references, duplicate billing, unit rate variance (>2% tolerance), quantity-vs-GRN mismatches, cumulative PO cap breaches, and `$2,500` / `$10,000` approval routing tiers.
- **Human Approval Gate (`hitl-approval`):** `Approve Payment`, `Request Revision`, `Dispute`, `Reject`, and editable vendor variance memos persisted in SQLite WAL with an immutable `audit_log`.
- **Workbench UI (`ui/`):** React 18 + Vite + Tailwind operational workspace with KPI strip, filterable queue, detail drawer with line-by-line 3-way match table, monthly exception trend, and floating Copilot assistant (`base: './'`, relative `./api/...` paths).
- **Standalone MCP Server (`mcp/server.py`):** stdio + HTTP/SSE JSON-RPC 2.0 server with OpenTelemetry spans.

## Local Development & Verification

```bash
# Run Python unit & integration tests
PYTHONPATH=/opt/valqora-sdk:. pytest tests/unit tests/integration -v

# Build Workbench UI (Node 22+)
cd ui && npm install && npm run build

# Build & run non-root container
docker build -t invoice-approval-auditor .
docker run --rm -p 8080:8080 -e VALQORA_API_KEY=dev-key invoice-approval-auditor
```

## License
Licensed under the Apache License 2.0 · Copyright 2026 Valqora Technologies Limited.
