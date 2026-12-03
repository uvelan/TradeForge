# PR 59 · Trade Journal decision chart

## Before

At checkout 367556dd8770c6dc021e1780ac15f375c395aeb1, click Market Terminal → Trade Journal & Analytics, search for Genuine paired, then click the matching decision row. After the backend restarted and the active chart used Demo, the row opened a generic GBPUSD M1 Demo chart. No chart-capture read occurred and no historical replay opened. [Baseline JSON](journal-baseline.json) · [Baseline screenshot](journal-baseline.png) · [Baseline server log](journal-baseline.log)

The first implementation also offered a replay action for a valid Demo chart image linked to a legacy plan. Clicking it returned an avoidable “no recorded replay bookmark” error because the capture had no frozen replay reference. [Linked legacy baseline JSON](journal-linked-baseline.json) · [Screenshot](journal-linked-baseline.png) · [Log](journal-linked-baseline.log)

## After

Activate **Return to decision candle** on the filtered trade row. The normal UI restores the saved Dukascopy EURUSD M1 primary replay, the 10:36 UTC cutoff, the New pane comparison placement and the separately selected GBPUSD M1 decision candle at 10:17 UTC on 2026-11-13. The actual session request uses the stored session ID. The browser began on Demo after a fresh application process started. The case first confirms that the archived decision is below a newer row in the journal’s normal descending order, then locates it through search. [Browser receipt](journal-corrected.json) · [Reopened chart](journal-reopened.png) · [Server log](journal-corrected.log)

Journal rows with an intact capture and no replay bookmark, or with no capture link, offer only **Open instrument chart**. The paginated API classifies the row in its journal query. The browser checks the user’s selected capture on demand. For the already displayed EURUSD M1 instrument, the generic action leaves the paused replay. A damaged snapshot reports its checksum mismatch in the journal, and a missing snapshot reports that the linked capture is unavailable. Both offer the separate instrument action. The run observed zero paper, trade or journal writes during reconnection. The backend regressions verify classification across pagination and confirm that an intact image remains readable while its damaged replay session fails verification with HTTP 409. [Legacy controls](journal-linked-corrected.png) · [Damaged capture](journal-damaged.png) · [Missing capture](journal-missing.png) · [Backend result](journal-eligibility-pytest.log)

## Rerun

From the repository root, run .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.pr59.journal-server corrected. The runner uses loopback ports 8503 and 4503, a temporary catalog/database, a new Chromium profile for each phase, and the normal application. It imports the two retained 2026-11-13 Dukascopy M1 BID CSVs without changing them. It starts the API for fixture setup, stops that exact process, alters one capture and deletes another only in the temporary database, then starts a new API process against the same temporary store. Exit 0 means all browser assertions and the no-paper-events check passed. Copy the evidence folder first to preserve screenshots and outputs. To repeat the original baseline, use an isolated checkout of 367556dd and pass baseline. The linked-capture reproduction uses linked-baseline on the first implementation. [Server runner](journal-server.py) · [Chromium checks](journal-browser.mjs) · [Genuine import receipts](journal-imports.json)

Backend contract command is .\.venv\Scripts\python.exe -m pytest -q -ra -p no:cacheprovider research_backend/tests/test_chart_snapshot_lanes.py research_backend/tests/test_workflows.py. Result was 19 passes and zero failures.

