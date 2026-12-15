# India paper research candidate

Use the connected desk on loopback with a separate disposable profile. Real orders and basket handoffs are unavailable. Leave practice dispatch unset. No network read is proof of execution.

## Changes and compatibility

Startup creates additive paper audit, per-quote evaluation, routine claim, archive queue and cash dispute tables and financial indexes. It indexes older cash revisions without editing bars, receipts, journal IDs, saved rules or reports. Portfolio reports use version 3. Existing reports remain inspection evidence. A disputed source disqualifies a historical baseline. Compare digests in Data and practice, then document reviewer, rationale and selection in Portfolio. A new revision in a disputed group triggers review again. No automatic selection by recency resolves an overlap.

Halt locks Indian entries across restarts. A flat account needs a matching signed quantity ledger. For stranded positions start a read-only recording covering the same venue and symbols. Enter the reconciliation reason under Portfolio, continue exits and wait for subsequent eligible quotes. No price means no close. Inspect the original snapshot in paper_audit. Keep the lock for damaged evidence and restore only a verified backup.

## Inputs and assumptions

| Source | Scope and limits |
| --- | --- |
| [Upstox V3](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) | Authorized ISIN and venue, completed dates from 2022, 27-day M1 pages. [Kite](https://kite.trade/docs/connect/v3/historical/) recovery remains separate. |
| Dukascopy | Hourly archives, UTC, saved hashes and gaps. The queue pages by day. No assumed receipt clocks. |
| Upstox company, optional FMP | Explicit symbol and ISIN list, optional reconstructed membership check. Annual INR metrics use observation dates. Retrospective EPS estimates cannot establish pre-release consensus. |
| Calendar | Manual notices take precedence over synchronized hours and original NSE [2025](https://nsearchives.nseindia.com/content/circulars/CMTR65587.pdf) and [2026](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf) circulars. Other venue-years require explicit schedules for market jobs. Check revisions before use. |
| Strategy | Nested AND/OR conditions and signal rejection use closed cash bars. Forward peers share one recording. A missing peer suppresses decisions. Queue assumptions deduct units from each displayed side. Unchanged displayed size at the same price is not reused within an account. Sector limits require a user-supplied map valid throughout the run. |

Use Data and practice → Resumable downloads. Save the job ID to inspect later. Cancel stops future pages. Resume retries incomplete pages. Download receipts retain individual source failures. Original bar availability and current membership are separate questions. Never infer delisted history or exchange-wide coverage from the available subset.

The public BSE daily importer reads final cash bhavcopies by date, equity ticker and ISIN. [13 November 2025 sample](https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20251113_F_0000.csv) is a daily reference only. Underlying history, provider availability and future archive access are not guaranteed.

Use the calendar API with optional breaks, for example `"breaks":[["11:00","11:30"]]` in IST. Cash sessions freeze their segment boundaries. Post-open review uses the first five exchange minutes and the latest closed minute within the first half hour. It requires an unbroken recording from the open, the latest two-sided observation and a one-share estimated cost. These are sampled indications. A disputed instrument-day also quarantines later partial pages. A resolution admits only the chosen revision. A waiting peer, missing receipt or gap cannot establish a new strict decision. Frozen replay starts at the latest committed checkpoint before the requested sequence. Old accounts without these records do not support frozen replay.

Saved cash strategy versions can be checked under Replay at the selected closed minute. This is a historical publication view, separate from strict forward receipt checks. Supply the full synchronized session digests for SMT peers. The optional membership receipt limits portfolio and rolling tests to supported symbol intervals without claiming full index coverage.

Use explicit INR action records for dividends and rights. Cash amounts and prior close use whole paise. The retrospective chart scales pre-event prices by the remaining fraction of prior close for a dividend and the theoretical ex-rights price divided by prior close for a rights issue. Only supplied share splits or bonus ratios change historical volume. Ambiguous simultaneous actions require manual review. No action series can replace an original trading session.

In Portfolio select **Manual paper account** and attach a current Indian recording. Under Feed the chart shows the matching account and its latest processed sequence. Stage a risk-sized long or short, cancel the pending signal, tighten an existing paper stop in paise or request an exit. New risk requires a current reconciled cursor. An instruction cannot fill on its own observation. A stop change cannot widen risk. Emergency halt still applies to every account.

After paper settlement use **Verify outcome and link to journal**. Recomputed fills, closing records and cash must agree. A repeated request returns the same journal identity. Review rapid re-entry, concentrated activity and risk-overrun flags in the context of the original entries. These prompts do not establish motive.

## Dated listings and filings

Under **Data and practice → Resumable downloads** import a JSON object containing a `listings` array. A listing has `venue`, `symbol`, `isin`, `start`, a public HTTPS `source` and optional `end` and `provider_id`. Use ISO dates. Start is inclusive, end is exclusive. End an old symbol on the effective date of a rename and start the new one on that date. Close the interval at delisting. A changed ISIN needs a separate record. The register rejects overlapping identifiers within a venue. A receipt freezes supplied evidence without certifying it.

For a dated NIFTY 500 cohort, synchronize membership, provide the register, enable membership, clear the issuer list and select **Queue issuer refresh**. Missing mappings block the batch. Use an explicit list for smaller groups. The date selects identities. The refresh records newly observed data with today's receipt time. No automatic provider access occurs until you request the refresh. Annual requests need FMP access. For dated backtests, the optional register currently accepts Upstox cash sessions with the matching venue and ISIN. Other providers cannot verify that mapping. A register alone cannot remove survivorship bias.

Use **Research** for cited statements and revised vintages. Screen by annual, quarterly or trailing period and statement scope. The latest eligible record per issuer must match currency, period, frequency, scope and sector to contribute to the peer median. Unknown metadata remains labelled. Delivery and flow views cover up to 20 distinct IST publication dates. The latest visible revision wins within a date. News matching uses symbol, normalized headline, IST publication date, event time and reported values. Original sources remain available. This conservative rule can miss paraphrases or group repeated headlines.

Event windows require five adjacent minutes on each side of availability. The optional sector comparison freezes classifications at window start, excludes the target and tests the first 50 alphabetic peers against identical minute opens from the same venue and provider. Excess returns are percentage points. Peer standard errors assume independence and cannot establish causation. An absent matching benchmark or sector remains unknown. In the public catalog, [USD/INR](https://fred.stlouisfed.org/series/DEXINUS) and [WTI crude](https://fred.stlouisfed.org/series/DCOILWTICO) use FRED dates with missing observations rejected. Revised daily values have no strict release timestamp. They are context only, like the separate daily global and India VIX charts.

## Version 4 evidence

New strategies share one cash evaluator. CHOCH requires a break against consistently moving highs and lows. PSP requires opposite bodies on the same closed interval. PRIOR tests the adjacent prior interval. SESSION tests the first complete intervals since the effective segment opening. These definitions are specific to the cash editor. A missing gate, including in an invalidation, blocks entry. Version 3 frozen paper batches retain the earlier missing-data behavior. No old report or journal is rewritten.

Daily decision tuples contain the entry minute index, reason, direction and optional gate outcomes in structure, expression and invalidation order. The last input minute precedes entry. A matching saved version is reported only for identical settings. The sign test counts positive held-out days excluding ties and applies a Bonferroni adjustment across the attempted grids. Serial dependence can invalidate its assumptions. Pair correlations use common days including observed zero returns. Simultaneous worst losses are a stress scenario. These measures never select a variant. Gross unrealized marks expire after five seconds and exclude exit costs.

Paper eligibility requires comparable flat, replayable version 4 accounts on distinct dates after the historical holdout, matching rules and universe, at least five sessions and 30 closed trades on each side, positive historical expectancy and no deterioration. A duplicate date prevents pooling. Sampling and top-of-book assumptions can still differ from exchange execution. No status enables broker routing.

The immutable `study_attempt` table is additive. The first practice answer for a study survives reload. Scores measure flag recognition by first flagged topic. They do not measure trading ability. Local-model output is limited to a curated drill selection. Structured screenshot readings must match the cutoff, settings, independently computed M1 values and last five labels. These checks cannot authenticate pixels outside the extracted evidence.

## Windows acceptance

Run from a clean repository with an explicitly verified 40-character candidate SHA, Python 3.13 x64 and Node 24. Set only the three source variables documented in LOCAL_VERIFICATION.md to independent approved snapshots outside TEMP and outside profiles. Retain before and after inventories privately.

```powershell
pwsh -NoProfile -File scripts/verify-market-candidate.ps1 -ExpectedSha $sha
```

The command verifies the remote SHA, installs locked dependencies in a detached checkout, prints the 13 and 14 group plans and runs only private jobs. Exit 2 means blocked, 1 means failed. Missing sources are never synthesized. Keep logs private. After review use git worktree remove on the clean detached verification checkout and archive private-evidence before retiring the disposable environment. The full public matrix belongs in Actions.

## Backup and rollback

Stop services first. From the matching application checkout use a fresh backup location and restore into a new profile.

```powershell
python -m scripts.forex_backup create .\storage D:\TradeForgeBackups
python -m scripts.forex_backup verify D:\TradeForgeBackups\<snapshot>
python -m scripts.forex_backup restore D:\TradeForgeBackups\<snapshot> D:\TradeForgeRestored
```

Keep the upgraded data separately. Roll back code and the matching pre-upgrade profile together. Do not reopen an old build against an active account or use rollback to bypass a halt.
