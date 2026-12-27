# HMO Pre-Authorization (PA) & Rejection Policy

## Section 3.1 — Mandatory PA Procedures
All inpatient admissions, surgical interventions, obstetric deliveries (e.g. O82), and specialist imaging require an approved `pa_code` issued prior to claim submission (except documented life-threatening emergencies reported within 24 hours).

## Section 3.4 — Automated Adjudication Holds
Claims flagged as `missing_pa` must be held in `pending_review` until provider care coordinators supply emergency admission notes or retroactive medical director approval. Unverified claims older than 30 days are auto-rejected.
