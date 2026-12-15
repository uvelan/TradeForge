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
| Strategy | Nested AND/OR conditions and signal rejection use closed cash bars. Forward peers share one recording. A missing peer suppresses decisions. Queue assumptions deduct units from each displayed side. Snapshot size can recur. |

Use Data and practice → Resumable downloads. Save the job ID to inspect later. Cancel stops future pages. Resume retries incomplete pages. Download receipts retain individual source failures. Original bar availability and current membership are separate questions. Never infer delisted history or exchange-wide coverage from the available subset.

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
