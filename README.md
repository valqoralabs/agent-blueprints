# Valqora Starter Agents

Production-grade 5-folder agent starter template and reference examples for **[Valqora Studio](https://build.valqoralabs.com)**.

## Repository Layout

- [`template/`](./template/) — Canonical 5-folder agent starter template (`agent/`, `mcp/`, `infra/`, `ui/`, `tests/`, root `agent.py` shim, `Dockerfile`, `requirements.txt`, and `TEMPLATE_CONTRACT.md`).
- [`examples/customer-support-triage/`](./examples/customer-support-triage/) — 5-folder customer support triage agent (`SPEC.md`, deterministic SLA rules, HITL approval queue, standalone MCP server, Clean White 3-Zone UI, and tests).
- [`examples/invoice-approval-auditor/`](./examples/invoice-approval-auditor/) — 5-folder AP invoice auditor (`SPEC.md`, deterministic PO/$2,500 threshold rules, finance sign-off gate, standalone MCP server, Clean White 3-Zone UI, and tests).

## Architecture Highlights (`template/`)

1. **`agent/`**: `app.py` (`compile_flow("agent/agent.flow.json")`, OTel spans, `_orig_invoke`, `(state, config=None)` with `thread_id`, `get_state`, `execute_action`), `agent.flow.json` (`Qwen/Qwen3.8-27B` 5-node DAG), `prompts.py`, `domain/` (0-LLM deterministic rules + audited actions), `guardrails/` (fail-closed pre-LLM & post-LLM checks), and `mcp_client.py`.
2. **`mcp/`**: Standalone MCP server boundary (`manifest.json`, `servers.yaml`, `server.py` supporting stdio + HTTP/SSE JSON-RPC 2.0 with `service="mcp-server"` OTel spans, `Dockerfile`).
3. **`infra/`**: Declarative `config.yaml` (`agent.mode`, `data.provider: inbuilt|external`, `memory.provider: inbuilt|external`, `mcp.expose_server`), SQLite WAL <-> `valqora.connectors.DBConnector` (`VALQORA_CUSTOMER_DB_DSN`), SQLite WAL <-> Postgres `AgentCheckpointer` (`VALQORA_AGENT_MEMORY_DSN`), single-flight `sync.py`, `.env.example`, and `docker-compose.yml`.
4. **`ui/`**: Node 22 + Vite + React 18 + TypeScript + Tailwind Clean White 3-Zone Operational Workspace (`base: './'`, relative `./api/*` and `./ask` calls, lightweight SVG `TrendChart`, Markdown `AssistantWidget` with `thread_id`, and `RuntimeView`).
5. **`tests/`**: Unit (`rules`, `guardrails`, `infra`), integration (`mcp_server`, `api`), and live `/ask` evaluation gates (`golden_cases.json`, `test_live_ask.py`).

## Verification Commands

```bash
# Python unit & integration tests
PYTHONPATH=/opt/valqora-sdk:./template pytest template/tests/unit template/tests/integration -v

# Frontend build (Node 22+)
cd template/ui && npm install && npm run build
```

## Resources

- **Platform Home:** [valqoralabs.com](https://valqoralabs.com)
- **Builder Studio:** [build.valqoralabs.com](https://build.valqoralabs.com)
- **Learning Portal:** [learn.valqoralabs.com](https://learn.valqoralabs.com)
- **YouTube Tutorials:** [youtube.com/@valqoralabs](https://www.youtube.com/@valqoralabs)

---

Maintained by **Valqora Labs** ([Valqora Technologies Limited](https://valqoralabs.com)).
