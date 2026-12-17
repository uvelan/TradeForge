# Midnight phase 6 · forward validation

See [Phase 7 continuation research](continuation.md) for the subsequent entry-quality comparison.

## Decision

Retain the original defaults. Neither experimental policy improved the phase 5 historical win rate or net R. Neither controls live or paper orders. The replay selector includes both experiments under **Adaptive Midnight → Decision policy**.

The six broker/pair histories contain 9,170 scheduled pair sessions. MetaQuotes Demo and Exness Standard span January 1, 2021 through December 16, 2026. Dukascopy ends August 31, 2026. Every original phase 5 case was replayed and compared with the stored control ledger. These are previously studied sessions. Counts across feeds include overlapping currency events and do not describe independent trades in a portfolio.

| Historical comparison | Qualified | Closed | Wins | Win rate | Total R |
| --- | ---: | ---: | ---: | ---: | ---: |
| Phase 5 control | 177 | 51 | 16 | 31.37% | +3.045 |
| Extra discovery alone, diagnostic | 197 | 53 | 16 | 30.19% | +1.539 |
| Confirmation check, primary challenger | 173 | 42 | 11 | 26.19% | −5.172 |
| Spread history, exploratory | 177 | 47 | 14 | 29.79% | −0.507 |

The 2,548 new patterns produced 20 additional qualifying orders. Eighteen did not fill. The two fills lost a combined 1.506R. The discovery diagnostic combines the original orders with the additional admissions only after checking that their execution intervals are disjoint. Its script fails on overlapping positions or orders. It is a historical attribution check, not a deployed strategy.

The **confirmation check** requires the final M3 close to hold the broken swing and at least half of the displacement body. Its discovery scan includes intact M15 gaps from the preceding New York evening and a break of the three-candle range after a five-bar liquidity sweep. Missing evening quarters reset context. New decisions cannot displace a blocked decision. The new check skipped 24 existing orders including five winners. The added discoveries could not compensate.

**Spread history** was designed after seeing the first result and is exploratory. It compares the same broker and pair above or below a spread-to-risk ratio of 10%. It takes one close per session from the last ten eligible historical sessions and abstains when at least eight support that group, less than a third won and realized R was negative. This comparison does not enter the primary forward score.

Both paths retain the risk cap, levels, external targets, minimum reward, quote age and spread limits, calendar, direction, volume, impulse, structure, broker provenance, quality veto and single-slot execution simulator. No history is duplicated as a new training sample. The simulator uses historical bid/ask quotes with the original zero additional commission and slippage assumptions.

## Independent forward protocol

The primary comparison was registered on December 17, 2026 at 02:02:42 UTC before the December 17 New York session. The registration pins source, rules, training populations and broker inputs. The first permissible score is December 17 at 05:01 New York. The one-shot capture targets 05:05 New York (15:35 IST). The local process must remain available. Broker availability and publication times can delay individual feeds. It does not create a recurring task.

Only **phase 5 versus the primary challenger** is scored prospectively. The comparison freezes training at registration. Each broker advances chronologically from its first unseen weekday. Both pairs are scored together with same-feed quotes, 20 prior weekday partitions, tick-derived previous-day context and cutoff-aware economic calendar evidence. Each result references the previous receipt. The worker rejects early scores, reused dates, mismatched inputs, drifted code and truncated current-session quotes. Unavailable inputs remain pending. The post-close replay is prospective research, not proof of live fills. Session count and missing data must accompany any later performance assessment.

## Reproduction

The current local output directory is `storage/runtime/midnight-forward-20261217`. Its `registration.json` and `spread.json` store the two distinct registrations. `summary.csv` separates historical and prospective results. `changes.csv` contains per-case comparisons and cutoff replay links. `status.csv` identifies the next eligible session. `capture.log` and `capture-status.json` record the one-time collection attempt. The latter appears when a feed finishes its attempt.

Use the existing root when updating a registered study. The following read-only data collection command waits for no future time and can retry unpublished feeds after the scheduled close. Completed broker days are skipped.

```powershell
$root = 'storage/runtime/midnight-forward-20261217'
.\.venv\Scripts\python.exe -m scripts.midnight_forward_capture $root 2026-12-17
```

For subsequent days, use the verified broker archive format with the current calendar. The scoring command validates the next unrecorded weekday. The example uses the MetaQuotes archive.

```powershell
.\.venv\Scripts\python.exe -m scripts.midnight_prospective $root brokers-mt5 --archive $archive --calendar $calendar
.\.venv\Scripts\python.exe -m scripts.midnight_forward_report $root
```

For a new historical comparison use an empty directory and new registration. This creates a new prospective start date.

```powershell
$root = 'storage/runtime/midnight-forward-recheck'
$py = '.\.venv\Scripts\python.exe'
foreach ($script in 'scripts.midnight_forward','scripts.midnight_cohort') {
    & $py -m $script $root register
    if ($LASTEXITCODE) { throw 'Registration failed' }
    foreach ($broker in 'brokers-mt5','exness','dukascopy') {
        & $py -m $script $root $broker
        if ($LASTEXITCODE) { throw "Replay failed for $broker" }
    }
}
& $py -m scripts.midnight_forward_report $root
& $py -m scripts.midnight_discovery_audit $root
```
