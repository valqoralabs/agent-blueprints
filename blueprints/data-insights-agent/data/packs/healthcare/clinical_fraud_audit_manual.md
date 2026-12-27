# Clinical Fraud & Upcoding Audit Manual

## Section 5.1 — Duplicate & Anomaly Flags
Automated adjudication flags claims for senior auditor review when any of the following occur:
- **Potential Duplicate:** Same `enrollee_id`, `provider_id`, and `icd10_code` billed within 48 hours without documented repeat emergency episode.
- **Tariff Upcoding:** Billed amount exceeds `tariff_ceiling_ngn` by **>15%** on routine outpatient or uncomplicated diagnoses.
- **Provider Accreditation Hold:** Claims from facilities with `contract_status = 'under_review'` must not auto-pay until NHIA renewal is confirmed.
