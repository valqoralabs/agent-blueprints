# Invoice Approval Auditor Agent

## Goal
Review incoming vendor invoices, verify PO matching and duplicate protection, calculate a risk score, and require finance manager approval whenever an invoice exceeds $2,500 or fails a policy check.

## Workflow
1. **Trigger:** Ingest an invoice payload from `sample_invoices.json` or an API trigger.
2. **Validate Invoice:** Check PO number, vendor status, duplicate invoice IDs, and line-item totals.
3. **Risk Router:** Classify as `auto_clear` (low risk) or `manual_review` (high value or exception).
4. **Approval Gate:** Surface exceptions in the built-in **App** dashboard with full audit trail and 1-click sign-off.
