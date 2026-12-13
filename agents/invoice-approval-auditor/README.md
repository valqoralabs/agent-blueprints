# Invoice Approval Auditor Agent

Validates incoming vendor invoices against purchase-order limits, highlights anomalies (duplicates, missing PO references, amount mismatches), and gates high-risk payouts for finance approval.

## Files
- `SPEC.md` — Plain-English specification for Valqora `/agent-builder`
- `agent.flow.json` — 4-node Studio workflow (`trigger -> validate_invoice -> risk_router -> approval_gate`)
- `sample_invoices.json` — Safe sample invoice records for testing
