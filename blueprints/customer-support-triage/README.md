# Customer Support Triage Blueprint

A self-contained, production-ready **Customer Support Triage Workbench** built for [Valqora Studio](https://build.valqoralabs.com).

## What's Included
- **Deterministic Triage Engine (`agent/domain/rules.py`):** Zero-LLM urgency scoring (0–100), SLA breach detection, refund-cap checks, repeat-contact churn signals, and security escalation triggers.
- **Policy-Grounded Reply Drafting:** Editable replies anchored to `data/policies.json` (`POL-SLA-ENTERPRISE`, `POL-SLA-ACCESS`, `POL-SLA-SECURITY`, `POL-REFUND-CAP`, `POL-REPEAT-CHURN`).
- **Mandatory Human Approval Gate (`hitl-approval`):** `Approve & Send`, `Request Revision`, `Escalate`, `Reject`, and `Save Draft` persisted in SQLite WAL with an immutable `audit_log`.
- **Workbench UI (`ui/`):** React 18 + Vite + Tailwind operational workspace with KPI strip, searchable/filterable queue, slide-over ticket detail drawer with rule evidence & audit trail, SLA trend chart, and floating Copilot assistant (`base: './'`, relative `./api/...` paths).
- **Standalone MCP Server (`mcp/server.py`):** stdio + HTTP/SSE JSON-RPC 2.0 server with OpenTelemetry spans.

## Local Development & Verification

```bash
# Run Python unit & integration tests
PYTHONPATH=/opt/valqora-sdk:. pytest tests/unit tests/integration -v

# Build Workbench UI (Node 22+)
cd ui && npm install && npm run build

# Build & run non-root container
docker build -t customer-support-triage .
docker run --rm -p 8080:8080 -e VALQORA_API_KEY=dev-key customer-support-triage
```

## License
Licensed under the Apache License 2.0 · Copyright 2026 Valqora Technologies Limited.
