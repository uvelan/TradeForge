# Midnight MT5 data and replay

Newly saved Midnight FVG versions use the v3 input identifier. The approved v2 calendar and original all-minute prior-day policy remain available for old locators. The rule thresholds, trading window and execution model are unchanged. A saved version retains its original inputs.

## Prior FX day

Only the previous 17:00 to 17:00 New York high and low tolerate missing minutes during the first five minutes of rollover. All available ticks from those minutes contribute. Any missing minute from 17:05 onward invalidates both levels. Current session M3, M15, H1 and execution continuity rules stay strict.

## Calendar

The restored schedule in [ff-restored.json](calendars/ff-restored.json) contains 406 verified snapshots across 47 represented weeks, including 18 December captures. It uses the [archive protocol](calendar-protocol.md). Some weeks have no capture and some first captures occur after a session. Missing evidence blocks strict qualification. A high-impact event inside the inclusive 30-minute window blocks it even with complete coverage.

While the live monitor is open for a new strict version using the restored schedule, the backend checks the original weekly JSON feed at most hourly after success and retries after five minutes on failure. It stores normalized revisions under the application storage directory in `midnight-weekly`. Live revisions take effect only after receipt. The last validated snapshot applies within its represented week until replaced. An unavailable feed cannot grant coverage for a new week. Opening the monitor after a session cannot create an earlier publication. Absent-calendar controls, custom schedules and original versions use their saved inputs.

## Replay both pairs

From the project root with the verified MetaQuotes-Demo partitions available, choose an unused output directory.

```powershell
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --rollover --out storage/runtime/midnight-v3-replay
```

The frozen quote population ends on November 30, 2026. The December test used direct MT5 tick reads and the same evaluator separately. Use the live MT5 monitor for today's New York session. The original annual replay uses `ff-weekly.json` without `--rollover`.

To acquire additional historical snapshots, use a fresh receipt directory per query. The end date defaults to today in UTC. Normalize together with earlier captures when their reporting weeks overlap. Retain the original manifests for saved versions.

```powershell
python -m scripts.midnight_calendar_acquire storage/midnight-calendar-v2 storage/runtime/midnight-cdx-dec --start 20261201 --end 20261216
python -m scripts.midnight_calendar_normalize storage/midnight-calendar-v2 storage/runtime/midnight-cdx-dec/acquisition.json storage/runtime/midnight-cdx-dec/normalized.json storage/runtime/midnight-cdx-dec/audit.json
```
