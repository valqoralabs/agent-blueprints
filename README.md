# Valqora Agent Blueprints

Production-ready AI agent blueprints and the canonical 5-folder starter template for **[Valqora Studio](https://build.valqoralabs.com)**.

Every blueprint under `blueprints/` is **100% self-contained** — zero cross-directory symlinks, zero `../` imports — so Studio's Git Import can extract a single `subdir` directly into a runnable agent workspace with a deterministic rule engine, durable SQLite WAL storage, standalone MCP server boundary, React Workbench UI, container image, and automated tests.

## Blueprint Catalog (`blueprints.json`)

Valqora Studio reads [`blueprints.json`](./blueprints.json) directly from `main` to populate the **Specialized Blueprints** catalog in **+ New / Import Agent**.

| Blueprint | Category | Path | Highlights |
| :--- | :--- | :--- | :--- |
| **Customer Support Triage** | Support | [`blueprints/customer-support-triage/`](./blueprints/customer-support-triage/) | Priority queue & SLA risk scoring, policy-grounded reply drafting, mandatory approval gate before send |
| **Invoice Approval Auditor** | Finance | [`blueprints/invoice-approval-auditor/`](./blueprints/invoice-approval-auditor/) | 3-way PO & rate variance checks, threshold-based approval routing, immutable audit trail |
| **Field Ticket Auditor** | Field Operations | [`blueprints/field-ticket-auditor/`](./blueprints/field-ticket-auditor/) | Contract rate-sheet line verification, AFE / PO cap & duplicate charge checks, supervisor sign-off with variance receipts |

## Starter Template (`template/`)

[`template/`](./template/) is the **canonical 5-folder Valqora agent starter template** (`agent/`, `mcp/`, `infra/`, `ui/`, `tests/`, root `agent.py` shim, `Dockerfile`, `requirements.txt`, and [`template/TEMPLATE_CONTRACT.md`](./template/TEMPLATE_CONTRACT.md)). Valqora platform builds and Coding Assistant hydration clone this directory directly into `/opt/valqora-starter-template/`.

> **Contract Stability:** `template/` and `template/TEMPLATE_CONTRACT.md` are preserved as stable platform contracts. Domain-specific showcase apps live exclusively under `blueprints/`.

## Repository Layout

```text
agent-blueprints/
├── blueprints.json                        # Machine-readable catalog consumed by Valqora Studio
├── template/                              # Canonical 5-folder starter template (keep stable)
├── blueprints/
│   ├── customer-support-triage/           # Self-contained Support Triage Workbench
│   ├── invoice-approval-auditor/          # Self-contained 3-Way PO & AP Audit Workbench
│   └── field-ticket-auditor/              # Self-contained Field Ticket & AFE Audit Workbench
├── examples/                              # Legacy paths redirecting to blueprints/
├── .github/workflows/ci.yml               # CI matrix across template/ and all blueprints/*
├── REVIEW.md                              # Contribution & blueprint review checklist
└── LICENSE                                # Apache License 2.0
```

## Quick Verification

```bash
# Validate catalog JSON & self-containment
python3 -m json.tool blueprints.json > /dev/null

# Run unit & integration tests for any blueprint (example: customer-support-triage)
PYTHONPATH=/opt/valqora-sdk:./blueprints/customer-support-triage \
  pytest blueprints/customer-support-triage/tests -v

# Build any blueprint UI (Node 22+)
cd blueprints/customer-support-triage/ui && npm install && npm run build
```

## Using a Blueprint in Valqora Studio

1. Open **[build.valqoralabs.com](https://build.valqoralabs.com)** and click **+ New / Import Agent**.
2. Choose **Generic Starter** (`template/`) for a blank canvas, or select a card under **Specialized Blueprints** (`customer-support-triage`, `invoice-approval-auditor`, or `field-ticket-auditor`).
3. Studio imports only the blueprint's `subdir`, builds the Workbench UI, initializes SQLite state, and wires `POST /ask`, `GET /api/state`, `POST /api/action`, `POST /api/sweep`, and `GET /healthz`.

## Air-Gapped / Self-Hosted Mirroring

In air-gapped Valqora deployments, mirror this repository into your internal GitLab/Gitea server and configure `VALQORA_BLUEPRINTS_INDEX_URL` and `VALQORA_BLUEPRINTS_REPO_URL` (or set `VALQORA_BLUEPRINTS_INDEX_URL=off` to keep the Studio modal strictly offline using the embedded starter template).

## Resources

- **Platform Home:** [valqoralabs.com](https://valqoralabs.com)
- **Builder Studio:** [build.valqoralabs.com](https://build.valqoralabs.com)
- **Learning Portal:** [learn.valqoralabs.com](https://learn.valqoralabs.com)
- **YouTube Tutorials:** [youtube.com/@valqoralabs](https://www.youtube.com/@valqoralabs)

---

Licensed under the [Apache License 2.0](./LICENSE) · Copyright 2026 Valqora Technologies Limited.
