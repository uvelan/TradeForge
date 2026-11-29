# Integrated Forex release

The integration preserves #49, #53 and #56 on main and includes the feature commits from #50, #51, #52, #54 and #55. The app runs locally. Recorded observations, a qualifying research setup, and a simulated fill are separate evidence.

## Operator walkthrough

1. In Signal Explorer save a scan, reopen it, choose a result and open **Why it matched → Open exact replay**.
2. At the recorded transition select **Inspect London setup on M1**. Both original pins are checked. M1 witnesses must reproduce both archived candles at the selected clock and belong to the original feed. A source mismatch or missing child stops the handoff.
3. In the terminal inspector open **London CISD v1**. Step and rewind through M15 confirmation, M1 close, FVG formation and tag. The scan is a starting point; the London rule independently requires a confirmed, direction-matching M15 family. The 1:2 ratio is planned.
4. At a decision, attach the chart and create a plan or save a pass. The journal can reopen the bookmarked pane, bar and cutoff. Overview provides the most recent saved Forex checkpoint and recent decisions. The pass form supports model-specific checklist items and setup, mistake and emotion tags.
5. An active cash-funded EURUSD long can submit a paper market action. A CSV chart pin proves chart provenance. An independently verified BI5 quote is required for each fill. The simulated buy uses ASK and the sale uses BID. Commissions and modeled delivery delay are zero. The closed result in R uses realized USD divided by original risk at the executable entry and frozen stop. Shorts requiring margin are outside this cash simulator.
6. **Backtest London dates on this frozen archive** evaluates the selected dates independently using each session deadline. Unavailable history stays visible. Repeating a query returns a content-addressed report. Selecting a date after the replay clock is rejected. For longer data ranges use the existing Strategy Lab tools; this report uses the native capture's 5,000-bar limit.

## Provider and controlled evidence

[Inventory and SHA-256 pins](coverage.json). Eight paired M1 BID dates in November 2026 have zero eligible London setups under the documented default. On November 13 the ten candidates failed. The retained executable EURUSD BI5 files cover November 13 **2025**, 13:00–15:00 UTC (8,636 quotes). These sources cannot demonstrate a genuine London trade. Two bounded attempts to obtain the November 13 2026 10:00 UTC quote hour ended with curl timeout 28 and no provider Retry-After response.

Controlled M1 data derived from the worked bullish fixture tests the scan, M15-to-M1 handoff, pass, restart, and unchanged chart pins. Both the Chromium journey and public API regression import controlled bid/ask prices and test an explicitly submitted, completed long. The browser returns from its journal after a second restart. It first tries the identical action without quotes and verifies zero paper events. The genuine paper-price test uses a separately authored plan on recorded 2025 quotes.

## Backlog scope

| Item | Delivery or prerequisite |
| --- | --- |
| F1, U3 replay and feed | #52 clock stepping, scrub, gaps and closure controls; existing multi-pane and cutoff tests. Live MT5 delivery, correction and reconnect require a read-only terminal and attributable server clock. |
| F2, U4 drawings and layouts | #54 named layout import/export, existing drawing dock, Ray/Fibonacci and keyboard controls. The Layers panel links scoped drawings to their editor and source evidence to its inspector; indicator controls retain their existing library. |
| F3, U1, U2 saved scans | #49 and #53 provide saved presets, bounded pages, URL history, columns, match reasons, exact replay and displayed-page export. London Killzone, Today, Awaiting Close and Unplanned presets await clock and membership definitions. |
| F4 London playbook | #50 rules plus verified minute handoff, dated report and decision actions. Genuine full trade blocked by same-date execution evidence and a qualifying setup. MMXM and PSP require additional rules. |
| F5 sessions and FVGs | #55 session levels, configurable hours and sweeps. Existing replayed zone receipts provide cutoff-specific mitigation depth and time. Premium/discount, session opens, NDOG/NWOG, range statistics and Asia bias need agreed definitions. |
| F6 indicators | PSP, HTF EMA/MACD, squeeze, optional WaveTrend, inverse FVG and breakers deferred until numerical definitions and licensing are settled. VWAP, volume profile and order flow require suitable volume or trade evidence. Pine importing and repainting indicators deferred. |
| F7, U5 journal and Overview | Verified bookmark reopen, append-only entries, journal filters and paper receipt inspection. Overview exposes recent decisions and session resume. Passes and journal lessons support model-specific checklists and structured tags; the session and setup facets include authentic tagged passes. Equity curves, outcome heatmaps and win-rate rankings await a representative reconciled outcome set. |
| F8 market context | Existing Data Trust/source freshness. Replay-safe macro calendar requires an attributable event/revision history. Currency strength needs verified multi-pair coverage. NSE deferred until Forex acceptance. |
| F9 exports and bulk actions | Saved-scan displayed page CSV/JSON on main. Other library export formats, bulk writes, language filtering and alerts deferred pending scope, deduplication and freshness rules. |
| U6, U7 offline/mobile | #51 bundled fonts, density, focus, reduced motion and responsive controls. Existing Chromium checks at 320, 375, 768 and 1440 px. Broader component extraction deferred. |

## Review methods

Prototype walkthroughs located the missing handoff between the exact signal replay and native M1. Frontend-design and impeccable informed the adjacent M1 action, scoped feedback, reusable checklist and focusable Layers actions. Systematic-debugging isolated two final-journey failures: a hidden invalid tag blocked form submission, and the older paper test expected an unavailable 2025 comparison instrument. The controlled browser journey checks the resulting pass, explicit paper order, net R and reviewed bookmark. The ponytail-review checklist was applied to source claim verification, matching M1 witnesses, immutable replay identity, missing inputs and cutoff bounds. Owner review is independent of this implementation.

## Reproduction (PowerShell)

```powershell
.venv/Scripts/python -m scripts.forex_release_inventory K:/Projects/TradeForge/storage/research storage/coverage.json
.venv/Scripts/python -m pytest -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run e2e -- --retries=0
# Use a disposable copy of the prepared drawing workspace and its matching genuine-csv.json.
npm.cmd --prefix frontend run e2e -- --config playwright.native-drawing.config.ts --retries=0
node frontend/capacity-e2e/verify-native-replay-browser.mjs --london-setup --workspace storage/london --output storage/london.json --api-port 8846 --ui-port 4846
node frontend/capacity-e2e/verify-native-replay-browser.mjs --forex-decisions --workspace storage/forex --output storage/forex.json --csv K:/Projects/TradeForge/storage/tf-i08e-source --bi5 K:/Projects/TradeForge/storage/t06-input --api-port 8847 --ui-port 4847
.venv/Scripts/python -m scripts.verify_plan_paper --reviews --output storage/paper.json
```

Rollback by reverting the eventual integration merge with Git's first-parent revert and restarting the API and frontend. Existing receipts remain in the local database. Public historical admission is 160 cutoffs, historical intents retain AWAITING_EXECUTION_VALIDATION and production recorded trading is BLOCKED.
