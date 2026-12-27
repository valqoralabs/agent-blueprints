# NFIU goAML Suspicious Transaction Reporting Playbook

## Section 2.1 — STR Trigger Indicators
Analysts must review alerts flagged for any of the following patterns:
- **Structuring / Smurfing:** Multiple inbound or outbound NIP transfers clustered just below reporting thresholds within a 2-hour window.
- **Rapid In-Out Velocity:** Outbound transfer of >=85% of funds within 15 minutes of a large inbound credit.
- **PEP / Watchlist Match:** Any hit scoring >=75 requires manual identity verification and senior compliance sign-off.

## Section 2.4 — Filing Timeline
Confirmed suspicious transactions must be submitted as XML reports to the Nigerian Financial Intelligence Unit (NFIU) via **goAML** within **24 hours** of alert confirmation. Do not notify the customer prior to filing.
