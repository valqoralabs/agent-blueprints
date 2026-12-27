# Valqora Starter Agent Template Contract

template_version: 1.2.0

## 1. Architecture Overview (5-Folder Layout)

Every Valqora agent instantiated from `template/` uses a strict, modular 5-folder architecture beneath `<agent-slug>/` (plus `<agent-slug>/SPEC.md` generated first by `/agent-builder`):

```text
<agent-slug>/
├── SPEC.md                        # Generated first per agent (domain entities, rules, mode, criteria)
├── TEMPLATE_CONTRACT.md           # This contract (Keep-As-Is)
├── agent.py                       # Thin root shim: `from agent.app import app` for `python3 -m valqora.serve`
├── Dockerfile                     # Root production container build (`python -m valqora.serve`)
├── requirements.txt               # Python runtime dependencies
├── agent/                         # Flow wiring, prompts, domain logic, guardrails, MCP client
│   ├── __init__.py
│   ├── app.py                     # `compile_flow("agent/agent.flow.json")`, OTel, `_orig_invoke`, `get_state`, `execute_action`
│   ├── agent.flow.json            # 5-node `Qwen/Qwen3.8-27B` visual DAG
│   ├── prompts.py                 # Mode-aware system prompt builder
│   ├── mcp_client.py              # Connects to standalone `mcp/server.py` & `mcp/servers.yaml`
│   ├── domain/
│   │   ├── __init__.py
│   │   ├── models.py              # Typed domain dataclasses
│   │   ├── rules.py               # Deterministic 0-LLM rules, KPIs, and overview snapshot builder
│   │   └── actions.py             # Audited operator/autonomous actions honoring `agent.mode`
│   └── guardrails/
│       ├── __init__.py
│       ├── pre_llm.py             # Fail-closed prompt policy, SQL mutation & read-only checks
│       └── post_llm.py            # Fail-closed zero-secrets & PII sanitization
├── mcp/                           # Standalone MCP server boundary
│   ├── __init__.py
│   ├── manifest.json              # Declared MCP tools & permissions
│   ├── servers.yaml               # Local inbuilt MCP server + optional external MCP entries
│   ├── server.py                  # Standalone stdio + SSE/HTTP JSON-RPC 2.0 server (`service="mcp-server"` OTel)
│   └── Dockerfile                 # Standalone MCP server container image
├── infra/                         # Declarative config & Data/Sources/Memory/Sync adapters
│   ├── __init__.py
│   ├── config.yaml                # Single declarative surface (`agent.mode`, `data.provider`, `memory.provider`, `mcp`)
│   ├── config.py                  # Typed YAML/env config loader & enum validator
│   ├── database.py                # SQLite WAL (`data/state.db`) <-> external `valqora.connectors.DBConnector`
│   ├── sources.py                 # v1.2: CSV/XLSX + TXT/MD/DOCX/PDF ingestion, FTS5 search, external Postgres Data Dictionary
│   ├── memory.py                  # SQLite WAL (`data/checkpoints.db`) <-> external Postgres `AgentCheckpointer`
│   ├── sync.py                    # Optional single-flight `threading.Lock()` async delta sync helper
│   ├── .env.example               # Safe environment variable placeholders
│   └── docker-compose.yml         # Local multi-service stack (`agent`, `mcp-server`, optional `postgres`)
├── ui/                            # Clean White 3-Zone Operational Workspace (Node 22 + Vite + React 18 + TS + Tailwind)
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts             # `base: './'` for relative Studio & deployed routing
│   ├── tailwind.config.js
│   ├── postcss.config.js
│   ├── index.html
│   └── src/
│       ├── main.tsx
│       ├── index.css
│       ├── App.tsx                # Modular 3-Zone Workspace coordinator (< 250 lines)
│       ├── lib/api.ts             # Relative `./api/state`, `./api/action`, `./ask`, `./api/threads`
│       ├── components/
│       │   ├── AppShell.tsx       # Zone 1 icon rail + Zone 2 sticky header
│       │   ├── DataTable.tsx      # Search/filter operational table + Brief Assistant + Actions
│       │   ├── TrendChart.tsx     # Lightweight responsive SVG chart
│       │   ├── RichAnswerCard.tsx # v1.1: Verifiable chart, sortable CSV table, citations & SQL drawer
│       │   └── AssistantWidget.tsx # Zone 3 floating chat with Markdown renderer, RichAnswerCard & `thread_id`
│       └── views/
│           ├── OverviewView.tsx   # KPIs, trend chart, operational table, rules & audit feed
│           └── RuntimeView.tsx    # Live Data / Memory / MCP Inbuilt vs External status panel
└── tests/                         # Unit, integration, and live `/ask` evaluation tests
    ├── unit/
    │   ├── test_rules.py
    │   ├── test_guardrails.py
    │   └── test_infra.py
    ├── integration/
    │   ├── test_mcp_server.py
    │   └── test_api.py
    └── evals/
        ├── golden_cases.json
        └── test_live_ask.py
```

---

## 2. File Ownership Matrix (Must-Customize vs Keep-As-Is vs Optional)

### Must-Customize (Per Domain Agent)
- `SPEC.md` — Generate FIRST in `<agent-slug>/SPEC.md` before hydrating/editing code.
- `infra/config.yaml` — Set `agent.name`, `agent.slug`, `agent.mode` (`read-only` | `hitl-approval` | `autonomous`), `data.provider`, `memory.provider`, and `mcp.expose_server`.
- `agent/prompts.py` — Domain persona, grounding rules, provenance labels, and refusal policy.
- `agent/agent.flow.json` — Keep 5-node `Qwen/Qwen3.8-27B` DAG structure; customize node titles/subtitles/params to match the domain.
- `agent/domain/models.py`, `agent/domain/rules.py`, `agent/domain/actions.py` — Domain entities, 0-LLM deterministic math/thresholds, and mode-safe actions.
- `agent/guardrails/pre_llm.py` — Domain-specific prohibited mutation/policy patterns alongside core secret/SQL protections.
- `mcp/manifest.json` & `mcp/server.py` — Domain MCP tools and JSON schemas (preserving `service="mcp-server"` OTel instrumentation).
- `infra/database.py` — Domain SQLite schema, realistic domain seed data, and external `DBConnector` queries.
- `ui/src/views/OverviewView.tsx`, `ui/src/components/DataTable.tsx`, `ui/src/components/TrendChart.tsx` — Domain metrics, columns, charts, and quick-action prompts.
- `tests/unit/*`, `tests/integration/*`, `tests/evals/golden_cases.json` — Domain-specific test assertions and golden queries.

### Keep-As-Is (Platform Invariants)
- `agent.py` — Thin shim `from agent.app import app` required by `python3 -m valqora.serve`.
- `agent/app.py` — Preserve `compile_flow`, `init_otel_telemetry`, `_orig_invoke = app.invoke` (no broad `except Exception:` masking errors), `(state, config=None)` signature with `thread_id`, `app.get_state`, and `app.execute_action`.
- `agent/guardrails/post_llm.py` — Zero-secrets & PII sanitization.
- `infra/config.py`, `infra/memory.py`, `infra/sync.py` — Typed config, `AgentCheckpointer` adapter, single-flight sync lock.
- `ui/vite.config.ts` (`base: './'`) & `ui/src/lib/api.ts` (relative `./api/state`, `./api/action`, `./ask`, `./api/threads`).
- `ui/src/components/AssistantWidget.tsx` — Keep clean Markdown rendering (no raw `*asterisks*`) and `thread_id` persistence.
- `ui/src/views/RuntimeView.tsx` — Data / Memory / MCP Inbuilt vs External status visibility.
- `Dockerfile` & `requirements.txt` — Container build contract for Studio Publish (`python -m valqora.serve`).

### Optional (Enable When Needed)
- `mcp/servers.yaml` external entries — Enable when integrating external MCP servers.
- `infra/sync.py` — Enable when polling or incrementally syncing external connectors.
- `infra/docker-compose.yml` & `mcp/Dockerfile` — Use for local standalone container or external Postgres testing.

---

## 2.5. One-Screen Valqora SDK & HTTP Runtime Contract Sheet

### Exact SDK Imports (`PYTHONPATH=/opt/valqora-sdk`)
```python
from valqora import (
    compile_flow,
    CompiledFlow,
    tool,
    RequestContext,
    register_route,
    get_verified_user_email,
    init_otel_telemetry,
    trace_span,
    span,
    async_span,
    record_otel_span,
)
from valqora.connectors import DBConnector, GmailConnector, SlackConnector, GitHubConnector
from valqora.memory import AgentCheckpointer
```

### `CompiledFlow` Runtime Hooks (`agent/app.py`)
- `app = compile_flow("agent/agent.flow.json", handlers={...})` returns a `CompiledFlow`.
- `app.invoke(state, config=None)` (`POST /ask`): save `_orig_invoke = app.invoke` first, forward `thread_id` (`config={"configurable": {"thread_id": ...}}` or `state["thread_id"]`), and only return deterministic fallback text when `result.get("llm_fallback") is True`.
- `app.get_state()` or `app.get_state(ctx: RequestContext)` (`GET /api/state`): `ctx` is optional.
- `app.execute_action(payload)` or `app.execute_action(payload, ctx: RequestContext)` (`POST /api/action`): `ctx` is optional.
- `app.run_sweep()` / `app.run_sweep(ctx: RequestContext)` or `@app.sweep` (`POST /api/sweep`): returns the canonical deterministic sweep receipt (`status`, `headline`, `summary`, `findings_count`, `critical_count`, `pending_approvals`, `guardrail_blocks`, `llm_cost_usd`, `warehouse_bytes_billed`, `warehouse_cost_usd`, `items[]`) with zero fabricated costs.
- Thread inspection: `app.list_threads` (`GET /api/threads`) and `app.get_thread_history` (`GET /api/threads/<id>`).

### Custom `/api/*` Endpoints (`@app.route` & `register_route`)
- Register custom routes on `CompiledFlow` via `@app.route("/api/<name>", methods=("GET", "POST"))` or via `register_route(app, "/api/<name>", fn, methods=("GET", "POST", "PUT", "DELETE", "PATCH"))` (imperative or `@register_route(app, "/api/<name>", methods=...)`; works on both `CompiledFlow` and wrapper apps).
- Paths must start with `"/api/"` and have length `> len("/api/")` (`"/healthz"`, `"/ask"`, and `"/api/otel"` are reserved; `"/api/state"`, `"/api/action"`, and `"/api/threads"` remain on their built-in hooks).
- Handlers receive `ctx: RequestContext` (or zero args if `fn()` takes none):
  - `.method` (`"GET"`, `"POST"`, `"PUT"`, `"DELETE"`, `"PATCH"`), `.path`, `.raw_path`
  - `.query` (`dict[str, str]`, last value per key), `.query_multi` (`dict[str, list[str]]`)
  - `.headers`, `.header(name, default="")` (case-insensitive)
  - `.user_email`: server-verified `X-Valqora-User-Email` injected by Studio (`/dev/<agent>/`) and Apps Broker (`/applications/<id>/`), lowercased (`""` if absent; also via `get_verified_user_email(ctx)`)
  - `.body` (`bytes`, `<= 1 MiB` -> `413`), `.json(default=None)` (parses UTF-8 JSON; malformed payload raises `ValueError` -> `400`)
- Return a `dict`/`list` (`200` JSON) or `(status_code, payload[, headers_dict])` (`dict`/`list` -> JSON, `str` -> `text/plain; charset=utf-8`, `bytes` -> `application/octet-stream`).
- `valqora.serve` enforces Bearer auth (`401`) on all `/ask` and `/api/*` endpoints (`/healthz` stays open), `405` on unregistered methods, `400` on `ValueError`, `.status_code` (`400..499`) if set, and a fixed `500` on unexpected errors.

```python
@app.route("/api/progress", methods=("GET", "POST", "PUT", "DELETE"))
def handle_progress(ctx: RequestContext):
    if not ctx.user_email:
        return (401, {"error": "signed-in user required"})
    if ctx.method == "GET":
        return {"user": ctx.user_email, "step": ctx.query.get("step", "1")}
    payload = ctx.json(default={})
    return (200, {"user": ctx.user_email, "saved": payload})
```

### OpenTelemetry Instrumentation
- Call `init_otel_telemetry(service_name="agent")` in `agent/app.py` and `service_name="mcp-server"` in `mcp/server.py`.
- Record spans with `with span("...", service="agent", kind="SERVER"):`, `@trace_span(...)`, `async_span(...)`, or `record_otel_span(...)`. Studio and Apps Broker sync OTel spans automatically for `/ask` and custom `/api/*` requests.

### Forbidden Anti-Patterns (Never Do These)
- **NEVER** import or monkey-patch `valqora.serve._Handler` or `valqora.serve._Server`.
- **NEVER** write a custom HTTP server script or wrapper (always serve `agent.py:app` via `python3 -m valqora.serve`).
- **NEVER** create a local `valqora/` directory or `valqora/__init__.py` inside the workspace or agent directory (it shadows `/opt/valqora-sdk/valqora`).
- **NEVER** write recursive `app.invoke(...)` calls inside `invoke` (always delegate through `_orig_invoke = app.invoke`).
- **NEVER** wrap `_orig_invoke(...)` in a bare `except Exception:` block (only return deterministic fallback text when `result.get("llm_fallback") is True`).

---

## 3. Exact Verification & Build Commands

Run from the agent directory (`<agent-slug>/`), with `PYTHONPATH` including `/opt/valqora-sdk` (or repo root) and `.`:

```bash
# Single-Turn Batched Verification (UI production build + unit/integration + live /ask eval)
(cd ui && (test -d node_modules || npm install --no-audit --no-fund || ln -s /opt/valqora-starter-ui-deps/node_modules node_modules) && npm run build) && \
PYTHONPATH=/opt/valqora-sdk:. pytest tests/unit tests/integration tests/evals/test_live_ask.py -v
```

Drill into individual commands only if the batched verification fails or when running locally:

```bash
# Targeted unit & integration suite (offline-safe)
PYTHONPATH=/opt/valqora-sdk:. pytest tests/unit tests/integration -v

# Targeted live /ask evaluation gate (requires live Valqora inference gateway)
PYTHONPATH=/opt/valqora-sdk:. pytest tests/evals/test_live_ask.py -v

# Frontend production bundle only (Node 22+)
cd ui && npm install && npm run build

# Run runtime server locally
VALQORA_ENTRYPOINT=agent.py:app VALQORA_API_KEY=dev-key python3 -m valqora.serve
```

## F28 Production Primitives (`valqora` SDK & Control Plane)

- **Streaming Copilot (`POST /ask/stream` & `ui_context`/`ui_actions`):**
  - `POST /ask` and `POST /ask/stream` accept an optional `ui_context: dict`.
  - Implement `invoke_stream(state)` yielding `{"event": "token"|"tool_call"|"ui_action"|"done"|"error", "data": {...}}` (or raw `str` token chunks), or return `ui_actions: list[dict]` from `invoke()` / tools.
  - Both `/applications/{id}/ask/stream` and `/dev/<agent>/ask/stream` flush SSE chunks unbuffered.
- **Hybrid Long-Term Memory & Embeddings:**
  - `HybridMemoryStore` (`from valqora import HybridMemoryStore`) provides read-write semantic + episodic memory (`upsert`, `record_episode`, `get`, `delete`, `list_episodes`, `search` with RRF over lexical + vector + metadata predicates) using Postgres/`pgvector` (`VALQORA_AGENT_MEMORY_DSN`) or SQLite WAL fallback. Keep strictly separate from read-only `DBConnector`.
  - `GatewayClient().embed(texts, model="text-embedding-3-small")` generates embedding vectors with live token metering.
- **Two-Way Messaging & Signed Webhook Passthrough:**
  - `TeamsConnector` (`valqora.connectors.teams`): Adaptive Card v1.4 builder (`Action.Execute` / `Action.OpenUrl`), Power Automate / Incoming Webhook (`VALQORA_TEAMS_WEBHOOK_URL`), and Graph channel post (`VALQORA_MS_GRAPH_TOKEN`).
  - `EmailConnector` (`valqora.connectors.email`): SMTP TLS/SSL (`VALQORA_SMTP_*`) and Microsoft Graph `sendMail` (`VALQORA_MS_GRAPH_TOKEN`) with threading headers (`In-Reply-To`, `References`).
  - Mount inbound external callbacks under `@app.route("/api/webhooks/<name>", methods=("POST",))` and authenticate fail-closed with `verify_webhook_request(ctx, secret=..., bearer_token=...)` (`valqora.webhooks`). The Apps Broker wakes sleeping apps and forwards signature headers (mapping inbound `Authorization` to `X-Valqora-Webhook-Authorization`) while keeping all non-webhook routes cookie/token-gated.
- **Real Judge & Calibration Telemetry:**
  - Emit structured OTel spans (`valqora.judge.review`, `valqora.eval.calibration`) via `record_judge_span(verdict, raw_confidence, adjusted_confidence, ...)` and `record_calibration_outcome(action_id, predicted_value, actual_value, ...)`.
  - `get_calibration_summary()` returns live aggregates; default `CompiledFlow.get_state()` is domain-neutral and includes live `calibration`.
- **Durable Cron/Timezone Schedules (`POST /api/sweep`):**
  - `POST /api/v1/schedules` supports 5-field `cron_expr`, IANA `timezone`, and `target_path` (default `/api/sweep`, automatic fallback to `/ask` on `404`/`405`).
  - `POST /api/sweep` enforces fail-closed Bearer auth (`401` when missing/invalid) and returns the canonical receipt schema:
    `{"status":"ok","headline":"...","summary":"...","findings_count":0,"critical_count":0,"pending_approvals":0,"guardrail_blocks":0,"llm_cost_usd":0.0,"warehouse_bytes_billed":0,"warehouse_cost_usd":0.0,"items":[{"id":"ITEM-001","severity":"critical","title":"...","detail":"...","action_required":true}]}`.
  - Inspect execution history via `GET /api/v1/schedules/{agent}/runs`.
