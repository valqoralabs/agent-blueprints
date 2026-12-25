# Review Guide & Blueprint Quality Gate

All changes to `valqoralabs/agent-blueprints` must satisfy these invariants before merging to `main`.

## 1. Template Contract Invariant
- `template/` and `template/TEMPLATE_CONTRACT.md` are consumed directly by Valqora container builds and Coding Assistant hydration.
- Never delete, rename, or break `template/` or `template/TEMPLATE_CONTRACT.md`.
- Any change to `template/` must preserve all existing unit, integration, and UI build checks.

## 2. Blueprint Self-Containment
Each directory under `blueprints/<id>/` is extracted standalone by Valqora Studio Git Import:
- **Zero** symlinks pointing outside the blueprint folder.
- **Zero** `../` imports or file references crossing the blueprint boundary.
- Must include: `SPEC.md`, `agent.flow.json`, `agent.py` (with `agent/`), `mcp/`, `infra/`, `ui/`, `data/`, `tests/`, `requirements.txt`, `Dockerfile`, and `README.md`.
- Must be registered in root `blueprints.json` with exact matching `id`, `subdir`, `default_slug`, and `framework`.

## 3. Runtime & Security Invariants
- `Dockerfile`: multi-stage or clean runtime image, **non-root user**, exposes `8080`, includes `HEALTHCHECK` against `/healthz`.
- Relative frontend paths only: Vite `base: './'`, API calls `./api/...` and `./ask` (no hardcoded origin or leading `/api/...` paths) so apps work behind `/applications/{id}/` and `/dev/<agent>/`.
- Deterministic rules run with **0 LLM calls**; optional LLM drafting degrades cleanly to structured deterministic drafts when no gateway key is configured.
- Human-in-the-loop actions persist durably in SQLite WAL (`data/state.db` or `VALQORA_SQLITE_DB` / `STATE_DB_PATH`) with an immutable `audit_log`.
- Pre-LLM and post-LLM guardrails fail closed on SQL mutations, secret exfiltration, and PII leakage.

## 4. Public Repository Hygiene
Before opening or merging a PR, verify:
- Zero API keys, tokens, passwords, or `.env` files committed.
- Zero internal private IPs (e.g., RFC1918 lab addresses) or personal email addresses in code, docs, or synthetic data.
- Synthetic sample data only (no real customer records or proprietary source code).
- All contributions are licensed under Apache-2.0 (`Copyright 2026 Valqora Technologies Limited`).

## 5. Verification Checklist
- `python3 -m json.tool blueprints.json > /dev/null`
- `pytest` passes for `template/` and every `blueprints/*` directory.
- `npm run build` passes cleanly in `template/ui` and every `blueprints/*/ui`.
- GitHub Actions workflow `.github/workflows/ci.yml` is green.
