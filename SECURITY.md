# Security and data boundaries

This is an offline **synthetic-only** CLI. Never import real personal data, names, contacts, demographic/protected attributes, financial data, customer notes, credentials or sensitive business records. A synthetic-style ID does not guarantee anonymity.

Strict fixed schema, constrained synthetic ID format, whitelisted aggregate source labels, chronological validation and duplicate conflict detection reduce accidental corruption and exposure. No network requests, model calls, command execution or automated targeting/eligibility decisions. Aggregate outputs exclude individual IDs; cohort CSV contains month and numbers only, minimizing formula-injection risk. Input cannot be overwritten via the same output path; distinct existing output files may be replaced if specified.

Not production-ready: trusted local input only (not hardened malicious-file ingestion), no authentication/encryption, no retention policy, no differential privacy or minimum-group suppression, no audit logging. Small groups could reveal information from real datasets, so do not use real customer records. The app does not estimate lead quality, infer protected attributes, forecast conversion or make individualized recommendations.

Report security issues privately to the repository owner; never include personal data or secrets in public issues.
