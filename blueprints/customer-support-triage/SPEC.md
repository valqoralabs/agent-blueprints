# Customer Support Triage Blueprint (`customer-support-triage`)

## Mission
Triage inbound customer support tickets with deterministic (0-LLM) SLA and policy scoring, prioritize high-risk breaches and repeat contacts, draft policy-grounded customer replies, and enforce a **mandatory human approval gate** (`hitl-approval`) before any external response is sent.

## Operational Mode & Runtime Adapters
- **Agent Mode:** `hitl-approval` (external sends, refunds, and security escalations require operator sign-off).
- **Data Provider:** `inbuilt` SQLite WAL (`data/state.db`, overridable via `VALQORA_SQLITE_DB` or `STATE_DB_PATH`) seeded from `data/tickets.json` and `data/policies.json`, switchable to `external` Customer DB via `VALQORA_CUSTOMER_DB_DSN`.
- **Memory Provider:** `inbuilt` SQLite WAL (`data/checkpoints.db`) keyed by `thread_id`, switchable to `external` Postgres via `VALQORA_AGENT_MEMORY_DSN`.
- **MCP Boundary:** Standalone `mcp/server.py` exposing `list_records`, `get_record`, `evaluate_domain_rules`, `query_domain_sql`, and `get_runtime_status`.

## Deterministic Policy Rules (0 LLM Calls)
1. **`RULE-SLA-CRITICAL`** — Unresolved ticket with `elapsed_minutes >= sla_minutes * 1.5`.
2. **`RULE-SECURITY-ESC`** — Any ticket in `Security` category requires Security Response escalation and human sign-off.
3. **`RULE-REFUND-CAP`** — Credit/refund requests exceeding tier cap (`$250` Enterprise, `$100` Growth/Starter) require Lead/Finance sign-off.
4. **`RULE-SLA-BREACH`** — Unresolved ticket exceeding its category/tier `sla_minutes`.
5. **`RULE-REPEAT-CONTACT`** — Tickets with `prior_replies >= 3` are flagged for churn-risk supervisor review.
6. **`RULE-WITHIN-SLA`** — Clean ticket within SLA and policy limits.

## Urgency Score (0–100)
Computed deterministically from SLA utilization ratio, account tier weight (`Enterprise` +20, `Growth` +10, `Starter` +4), security boost (+25), refund-cap breach (+18), and repeat-contact count (`min(20, prior_replies * 6)`).

## Human Approval Workflow
Every ticket action writes an immutable entry to `audit_log`:
- `approve` — Approve & stage reply for sending.
- `request_revision` — Return draft for edits with reviewer note.
- `escalate` — Escalate ticket to Tier 2 / Security / Finance Lead.
- `reject` — Hold / decline outbound reply.
- `save_draft` — Persist edited policy-grounded reply draft prior to approval.

## Acceptance Criteria
- `pytest tests/unit tests/integration` passes 100% offline.
- `ui/` builds cleanly (`npm run build`) with `base: './'` and relative `./api/...` calls.
- Container builds cleanly as non-root user and responds `200 ok` on `/healthz`.
