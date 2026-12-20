# Scoring and alerts

The focused run passed 333 backend cases. A follow-up run passed all 18 price alert tests, including three additional cases. After restoring the edge schema used by the journal, all 23 price alert and journal discovery tests passed. These runs overlap. Both Playwright tests passed in an isolated profile. TestClient emitted a dependency deprecation warning.

| Feature | Market | Data source | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Ranking inputs | FX | Synthetic quotes | Reject negative age, crossed spread, zero cap and stale quotes | Quality falls to zero outside allowed bounds | FIXED AND VERIFIED | test_agent_rank.py |
| Decision breakdown | FX and NSE | Constructed cohorts via ranking API | Explain penalties, conflicts, sparse samples and occupied groups | Selected FX score reconciled to 0.7659R. Indian selection and abstentions rendered | FIXED AND VERIFIED | agent-ranking.spec.ts, test_agent_score.py, test_agent_selection.py |
| Recording watch | FX | Saved Dukascopy bid and ask M1 | Match independent direction calculations on every consecutive 11-bar window | 225,405 matches across nine rules | PASS | verify_recording_alert_archive.py |
| Quote thresholds | FX | Isolated capture store | One inclusive hit on fresh bid after arming | Late, pre-arm, future, stale and weekend quotes suppressed | FIXED AND VERIFIED | test_price_alerts.py |
| Cash thresholds | NSE and BSE | Controlled quotes and session overrides | Use last trade and respect trading sessions | Closed sessions and unknown BSE calendars suppressed | FIXED AND VERIFIED | test_price_alerts.py |
| Rule lifecycle | FX | Isolated API | Prevent duplicate thresholds and stale edits | Arm, pause, edit, resume, cancel, expire, acknowledge, delete and rearm passed | FIXED AND VERIFIED | test_price_alerts.py |
| Desktop notification | FX | Simulated browser notification and capture responses | One notification, no historical redelivery, usable at 390 px | Passed, including a repeated poll | PASS | price-alerts.spec.ts |
| Live broker events and OS delivery | All | External providers and desktop | Observe live triggers | No authenticated live recording or external notification used in this run | BLOCKED | Requires an active provider session and notification permission |

## Replay coverage

Checksums matched all 18 source partitions. Bid data spans 9–18 November 2026 UTC. Ask data covers 13 November only. The replay rejects conflicting timestamps and skips gaps.

| Symbol | Side | M1 bars | Contiguous windows |
| --- | --- | ---: | ---: |
| EURUSD | Bid | 11,383 | 11,229 |
| GBPUSD | Bid | 11,372 | 11,196 |
| EURUSD | Ask | 1,320 | 1,310 |
| GBPUSD | Ask | 1,320 | 1,310 |

Rules covered breakout, SMA cross, fair value gap, level cross, reclaim, engulf, inside break, break and retest, and sweep shift. The replay exercises rule evaluation only. It provides no evidence of live delivery or trading returns.

Run from the repository root with the project interpreter and original local partitions.

```powershell
.venv/Scripts/python.exe -m research_backend.tests.verify_recording_alert_archive storage/research/market/dukascopy
.venv/Scripts/python.exe -m pytest -q research_backend/tests/test_price_alerts.py research_backend/tests/test_agent_rank.py research_backend/tests/test_agent_score.py research_backend/tests/test_agent_selection.py research_backend/tests/test_agent_explain.py research_backend/tests/test_explanation_routes.py research_backend/tests/test_candidate_rules.py research_backend/tests/test_candidate_trials.py research_backend/tests/test_shadow_review.py research_backend/tests/test_shadow_outcomes.py research_backend/tests/test_walk_forward.py research_backend/tests/test_walk_review.py research_backend/tests/test_recording_watch.py research_backend/tests/test_smt_authority.py research_backend/tests/test_event_mobile.py
npm --prefix frontend run e2e -- price-alerts.spec.ts agent-ranking.spec.ts
```

Local logs are in `storage/agents-audit` under `scoring.log`, `price-alerts-final.log`, `alerts-playwright.log` and `alert-replay.log`. Browser screenshots are in `storage/agents-alerts-recheck`.

## Interpretation

Ranking uses fixed-point units of risk. The example subtracts 0.0000R uncertainty, 0.0000R drawdown cost and 0.0007R turnover cost from average net 0.7666R. The UI separates the research score from ranking eligibility. Historical evidence still passes through the existing implementation-version and replay checks.

Connected-market thresholds fire once per rule. Users can create a new rule after a trigger. There is no periodic cooldown. Desktop messages require the recording view to remain open. Deletion hides completed rules while retaining the underlying record. Cash alerts require a verified session calendar. Watch rules evaluate closed bars independently of connected-market price thresholds.
