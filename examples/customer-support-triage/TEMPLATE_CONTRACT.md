# Valqora Starter Agent Template Contract

template_version: 1.0.0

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
├── infra/                         # Declarative config & Data/Memory/Sync adapters
│   ├── __init__.py
│   ├── config.yaml                # Single declarative surface (`agent.mode`, `data.provider`, `memory.provider`, `mcp`)
│   ├── config.py                  # Typed YAML/env config loader & enum validator
│   ├── database.py                # SQLite WAL (`data/state.db`) <-> external `valqora.connectors.DBConnector`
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
│       │   └── AssistantWidget.tsx # Zone 3 floating chat with Markdown renderer & `thread_id`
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

## 3. Exact Verification & Build Commands

Run from the agent directory (`<agent-slug>/`), with `PYTHONPATH` including `/opt/valqora-sdk` (or repo root) and `.`:

```bash
# 1. Unit & integration suite (offline-safe)
PYTHONPATH=. pytest tests/unit tests/integration -v

# 2. Live /ask evaluation gate (requires live Valqora inference gateway)
PYTHONPATH=. pytest tests/evals/test_live_ask.py -v

# 3. Frontend production bundle (Node 22+)
cd ui && npm install && npm run build

# 4. Run runtime server locally
VALQORA_ENTRYPOINT=agent.py:app VALQORA_API_KEY=dev-key python3 -m valqora.serve
```
