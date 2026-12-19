# Technical interview / Guia de aprendizagem

## Demonstration
Run the fixed snapshot from the README, inspect two normalized duplicates removed, the cumulative funnel, and current-stage partition. Move the snapshot after Dec 20 and explain how a previously future-created opportunity and future win affect totals. Export JSON and cohort CSV; run the tests.

## Questions
**Why strict validation?** Invalid or contradictory milestone data distort denominators. Stop on conflicts with a clear line reference; don't silently choose the latest conflicting row.

**What is semantic deduplication here?** Same synthetic ID plus equal normalized source and event dates. UTC offset equivalence is recognized. It is not probabilistic person matching or deduplication of distinct IDs.

**How do reached and current stage differ?** A lost opportunity can have reached qualification or demo. Cumulative stage counts cover all that reached each milestone; current-state counts form a mutually exclusive partition of created opportunities.

**Why is cohort conversion right-censored?** Opportunities still active may ultimately close. A younger cohort has had less time to reach conversion. A fixed follow-up window and eligible mature cohorts would support fairer descriptive comparisons.

**What separates conversion from closed win rate?** Conversion includes all opened opportunities in denominator; closed win rate includes only terminal won/lost. Report both with denominator definitions; neither forecasts future behavior.

**What privacy risks remain?** Real CRM fields, even pseudonyms and timing, may identify people. Very small aggregates can leak information. Production requires authorization, data minimization, access control, retention and aggregation thresholds. This toy accepts synthetic IDs and whitelisted sources only.

**What was validated?** Nineteen automated tests, known synthetic counts, output export and byte reproduction. No production rollout or independent sales data assessment.

## Practice
1. Add a duplicate represented in another UTC offset and verify removal.
2. Add an inconsistent won-before-demo event and confirm validation fails.
3. Design a 30-day conversion metric using only cohorts with full 30-day follow-up.
4. Compare the funnel with a current-state partition; test that every lead maps to a single state.
5. Design a privacy-aware production aggregate without exposing individualized scores.

Honest CV bullet: "AI-assisted Python ETL prototype for synthetic CRM data, with strict schema validation, deduplication, UTC funnel snapshots, cohort conversion, aggregate exports and automated tests." Use only after independently reproducing and understanding the implementation.
