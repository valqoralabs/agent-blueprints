# Supplier SLA & Late-Delivery Penalty Framework

## Section 4.1 — Late-Delivery Credits
Deliveries exceeding the contracted `lead_time_sla_days` by more than **48 hours** accrue an automatic invoice credit between **2.5% and 3.0%** of delayed PO value (per supplier contract `late_penalty_pct`), deducted at reconciliation.

## Section 4.3 — Price Variance & Short Shipments
- **Billed Unit Cost Variance > 5%:** Any invoice billing more than 5% above `contracted_unit_cost_ngn` must be placed on AP hold pending category manager sign-off.
- **Short Shipments (< 90% Fill Rate):** Logged against supplier OTIF score; two consecutive misses trigger formal Vendor Corrective Action review.
