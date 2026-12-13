# Customer Support Triage Agent

Routes incoming customer support inquiries by urgency and category, drafts a clear policy-grounded reply, and queues replies for human review in Valqora Studio's built-in **App** tab.

## Files
- `SPEC.md` — Plain-English agent specification ready to paste into `/agent-builder`
- `agent.flow.json` — 4-node Studio visual workflow (`trigger -> classify_ticket -> draft_reply -> human_approval`)
- `sample_tickets.json` — Safe sample tickets for local testing
