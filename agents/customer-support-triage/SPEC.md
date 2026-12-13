# Customer Support Triage Agent

## Goal
Automatically read incoming customer support messages, assign a priority (`low`, `medium`, `high`) and category (`billing`, `access`, `bug`, `how_to`), draft a concise reply grounded in company policy, and stage every draft for human approval before sending.

## Workflow
1. **Trigger:** Receive a support ticket from `sample_tickets.json` or an HTTP request.
2. **Classify Ticket:** Categorize the request and flag urgent billing or security incidents.
3. **Draft Reply:** Write a helpful, polite response in plain English without exposing internal credentials or unverified promises.
4. **Human Approval Gate:** Present the draft and recommended priority in the built-in **App** review queue for 1-click Approve / Edit / Reject.
