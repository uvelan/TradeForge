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
| Calendar | Apply manual notices first, then synchronized hours, [dated amendments](ARCHIVE_COVERAGE.md#request-gaps) and NSE annual circulars for [2022](https://archives.nseindia.com/content/circulars/CMTR50560.pdf), [2023](https://archives.nseindia.com/content/circulars/CMTR54757.pdf), [2024](https://archives.nseindia.com/content/circulars/CMTR59722.pdf), [2025](https://nsearchives.nseindia.com/content/circulars/CMTR65587.pdf) and [2026](https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf). Supply explicit schedules for uncovered dates. Check revisions before use. |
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

Paper eligibility requires comparable flat, replayable version 5 accounts on distinct dates after the historical holdout, matching rules and universe, at least five sessions and 30 closed trades on each side, positive historical expectancy and no deterioration. A duplicate date prevents pooling. Sampling and top-of-book assumptions can still differ from exchange execution. No status enables broker routing.

The immutable `study_attempt` table is additive. The first practice answer for a study survives reload. Scores measure flag recognition by first flagged topic. They do not measure trading ability. Local-model output is limited to a curated drill selection. Structured screenshot readings must match the cutoff, settings, independently computed M1 values and last five labels. These checks cannot authenticate pixels outside the extracted evidence.

## Follow-up audit and upgrade

Forward accounts now use version 5 for new recordings. Version 4 remains the historical simulation format. Older committed forward checkpoints keep the original clock semantics. The next worker batch for an older active paired account clears staged entries and the partial comparison window and starts a fresh checkpoint. It preserves positions and pending protective exits. Peer observation and receipt must be ordered, known at evaluation, at most ten seconds old and aligned to the decision. A transport change discards incomplete setups and suppresses comparison with historical results. Drift also requires the same provider label and session windows. The manual early-exit prompt means a discretionary exit less than 60 seconds after entry. It is a question for review, not a judgment of the trader.

The optional **Continue history through each completed day** setting extends one FX instrument or a fixed list of up to twelve cash instruments. While the app is open, completed UTC days for FX or IST days for cash are appended in order. The immutable original request and last queued date are stored in the profile with an additive archive_follow table. Queued through a date does not mean all of its intervals were available. Check page statuses and receipts. Cancel pauses continuation and cancels queued work. Resume retries incomplete pages. A dated listing that no longer covers the symbol pauses continuation. Supply updated evidence as a new request. A verified market holiday is CLOSED. A missing trading day remains NO_DATA.

A dated register can supply a historical Upstox ISIN without a current ticker lookup. Current-symbol Kite recovery is unavailable for these pinned imports. A corrected overlapping page is preserved separately and both sides are quarantined. Compare the two digests in Data and practice. To resolve an ISIN conflict, supply a dated register covering the selected Upstox revision, reviewer identity and source rationale. Resolution evidence includes the mapping and register digest. The importer cannot certify the contents of a user-supplied register.

Saved cash versions now carry the selected identifier through historical, replay, rolling validation and forward requests. The server checks the venue and complete rules. Draft edits remove the selection pin. A discovery winner is a derived configuration. The original version is recorded as its development parent. In Research, filter by evidence type for earlier filing vintages. A provider scope is assigned only when the joined statements agree. A missing prior exchange session suppresses opening candidates. Revisions to the calendar and expired windows are checked when the scheduled receipt is committed.

## Windows acceptance

Run from a clean repository with an explicitly verified 40-character candidate SHA, Python 3.13 x64 and Node 24. Set only the three source variables documented in LOCAL_VERIFICATION.md to independent approved snapshots outside TEMP and outside profiles. Retain before and after inventories privately.

```powershell
pwsh -NoProfile -File scripts/verify-market-candidate.ps1 -ExpectedSha $sha
```

If the environment variables are unset but the approved PR 73 staging root is available, supply that directory as the optional parameter -ApprovedStage. The handoff uses only sources/T10, sources/Paired/research and sources/Midnight inside it. No script from the private stage is executed. Keep the original and staged approval inventories private. Check those hashes before and after running. A missing or invalid source is reported separately. Valid independent sources still run.

The private-only runner requires both original T10 test identities, paired capture and fresh-process reopen, two historical Midnight cases, one relocated-manifest case and the two operator examples on both save and review. All eleven checks require exact JUnit identities with no skips. The operator review starts a new backend and browser using the disposable paper journal. Controlled Midnight fixtures remain in the public and full plans. Final inventory fingerprints cover input contents, timestamps and sidecars. Detailed logs, JUnit, screenshots and diagnostics remain local.

The command verifies the remote SHA, installs locked dependencies in a detached checkout, prints the 13 and 14 group plans and runs only private jobs. Exit 2 means blocked, 1 means failed. Missing sources are never synthesized. Keep logs private. Keep the detached checkout during review. For a disposable run that needs no retained checkout, -RemoveCheckout removes only the verified clean worktree and keeps evidence. Otherwise after review use git worktree remove on the clean detached verification checkout and archive private-evidence before retiring the disposable environment. The full public matrix belongs in Actions.

## Backup and rollback

Stop services first. From the matching application checkout use a fresh backup location and restore into a new profile.

```powershell
python -m scripts.forex_backup create .\storage D:\TradeForgeBackups
python -m scripts.forex_backup verify D:\TradeForgeBackups\<snapshot>
python -m scripts.forex_backup restore D:\TradeForgeBackups\<snapshot> D:\TradeForgeRestored
```

Keep the upgraded data separately. Roll back code and the matching pre-upgrade profile together. Do not reopen an old build against an active account or use rollback to bypass a halt.

## Paper research verification

Drift compares all matching portfolio holdouts and forward accounts. List pagination does not define the sample. New split-session recordings preserve closed opening evidence across scheduled recesses. Each instrument must have observations in every scheduled minute to qualify. Reopening resets staged entries and depth. Earlier split recordings keep their original replay semantics and remain research only.

Under Data and practice, register dated listings and choose **Download dated minute history**. Enter a completed date range and optionally a synchronized NIFTY membership receipt. The queue intersects listing and membership intervals, splits ISIN changes and uses at most 27 days per page. A missing mapping blocks the cohort before writes. Without a membership receipt, every in-range listing for the selected venue is included. This requires authorized Upstox access for both NSE and BSE. Select a smaller range if the request exceeds 4,000 pages. A queue receipt alone does not establish coverage.

Use **Import cited exchange calendar** for a JSON object with a days array. Provide one venue, consecutive ISO dates including closures, closed as a boolean, an HTTPS notice reference for each date and the applicable IST start, end and breaks. Check every date against the exchange notice. A manual day takes priority over an imported or synchronized date. Unknown schedules stay blocked for routine jobs.

**Refresh NSE announcements** tries the exchange feed, then the pinned historical archive. Inspect the publication date, source and archival flag. A historical announcement cannot establish current news. The public preview also records archive provenance when RSS is unavailable. The preview retries the same completed FX hour from a second fixed Dukascopy host with the existing BI5 parser. It never fills a missing quote with a candle or invented tick.

**Check Kite and Upstox feeds** requests read-only snapshots for the named symbol. Inspect each quality, spread, delay and provider status. Credentials belong only in the authorized local environment. Keep the recording active before market open through the scheduled close. Review gaps, reconnects and token expiry. Compare each finished paper account using **Audit paper fills and feed quality**. The exported report checks the ledger against frozen replay and any linked journal. It reports simulated fill differences from the observed side, available displayed quantity and ambiguous or missing quotes. These are simulations. Keep independent sessions separate, repeat over multiple weeks and compare against an untouched holdout. Rehearse restore to a new profile with the backup procedure above.

**Draft entry rules with a local model** requires a configured local Ollama model. Drafts can only propose direction, base signal, window, volume threshold and structure conditions. Inspect the JSON before applying. Run a historical backtest with a distinct holdout and walk-forward checks. Use the existing explicit save action for a new rule version. No draft can submit orders or change risk controls.

The downloadable public preview covers ten NSE equities for 1–5 February 2021. Each session contains 375 M1 bars. The preview checks the Git blob digest, symbol, date and bar continuity before accepting each file. Its separate 500-company catalog includes daily data. Historical index membership and full-universe minute coverage remain independent checks.

### Interpreting the receipts

Drift uses a single database snapshot. A damaged portfolio payload can block calculation. Preserve the profile and investigate the evidence before retrying. A final audit requires the latest committed cursor for the evaluated session. An earlier replay prefix remains available for inspection. Journal text and its linked evidence must match. Export a new audit after linking a journal. The audit includes the rule digest, session, cursor, fill fees and quote sequence when the quote is unique.

New dated jobs retain their selection in the additive archive_cohort table for progress, cancellation and resume. Older jobs without a saved selection can recover it by submitting the identical request again. No existing queue pages or paper checkpoints are rewritten. New announcement facts retain the feed URL, digest and archive flag. Archive copies are excluded from current news counts. A model suggestion expires when the editor settings or pinned version change.

Before rollback, stop the workers and retain both the profile and the matching build. Restore the pre-upgrade backup into a separate profile as described above. Keep any newer recordings and reports for inspection. Never infer real execution authority from these checks.
