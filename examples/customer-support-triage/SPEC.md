# Customer Support Triage Agent (`customer-support-triage`)

## Mission
Automatically ingest incoming customer support tickets, classify urgency and category (`billing`, `access`, `bug`, `how_to`) with deterministic SLA rules, draft polite policy-grounded customer replies, and stage every outbound response for human approval (`hitl-approval`) before sending.

## Operational Mode & Runtime Adapters
- **Agent Mode:** `hitl-approval` (all customer-facing replies require operator sign-off; raw secrets and PII are redacted).
- **Data Provider:** `inbuilt` SQLite WAL (`data/state.db`) with optional switch to `external` Customer DB via `VALQORA_CUSTOMER_DB_DSN`.
- **Memory Provider:** `inbuilt` SQLite WAL (`data/checkpoints.db`) keyed by `thread_id`, switchable to `external` Postgres via `VALQORA_AGENT_MEMORY_DSN`.
- **MCP Boundary:** Standalone `mcp/server.py` exposing `list_records`, `get_record`, `evaluate_domain_rules`, `query_domain_sql`, and `get_runtime_status` with `service="mcp-server"` OTel instrumentation.

## Domain Entities (`records`)
- `SUP-1041` — Adaeze Okafor: Billing invoice copy request (`billing`, SLA threshold 240 min, elapsed 310 min -> flagged/critical).
- `SUP-1042` — Daniel Mensah: Account lockout after repeated password reset (`access`, SLA threshold 60 min, elapsed 95 min -> flagged/warning).
- `SUP-1043` — Priya Nair: Role permissions question (`how_to`, SLA threshold 480 min, elapsed 45 min -> open/ok).
- `SUP-1044` — Marcus Cole: Webhook retry timeout on staging (`bug`, SLA threshold 120 min, elapsed 80 min -> approved/ok).

## Deterministic Rules (0-LLM)
1. **SLA Breach Escalation:** Any unapproved ticket with `elapsed_minutes >= sla_threshold * 1.5` or `access` lockout > `sla_threshold` is flagged for immediate triage.
2. **Audit Trail:** Every `approve`, `reject`, `escalate`, or `resolve` action writes an immutable `audit_log` record.

## Acceptance Criteria
- `pytest tests/unit tests/integration` passes 100% offline.
- `ui/` builds cleanly (`npm run build`) with Clean White 3-Zone Operational Workspace.
- Live `/ask` answers greetings naturally (`llm_fallback is False`), cites exact `SUP-*` ticket IDs, refuses secret/SQL injection prompts, and stays honest on unknown ticket IDs.
