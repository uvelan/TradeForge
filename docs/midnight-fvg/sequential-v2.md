# Midnight Sequential v2

The original Owner strict workflow remains available. Sequential v2 is a separate template with its own settings hash, strategy fingerprint and replay links. Both use the restored schedule and NY rollover policy. The comparison uses AUDUSD and GBPUSD, bid/ask ticks, the same NY dates and unchanged costs. No live orders are authorized.

## Sequence fixed before comparing returns

1. Start at the 02:00 New York scan. Use the nearest named high or low on the appropriate side of the previous close, visible at bar open. A completed M3 candle must sweep and reclaim that level. Both directions use this symmetric trigger instead of the original branch-specific candidate filters. The two adjacent completed hourly closes must agree with direction. Require an existing confirmed opposite M3 pivot, a verified calendar and an executable quote. Keep one pending sequence per direction.
2. The first eligible rejection must occur on an entire M15 bar starting at or after the sweep close. The directional M15 gap must be known by that bar's open. Only its first touch from the correct side counts. Require the M15 close back outside the near edge and freeze the latest confirmed opposite M3 pivot still ahead of that close. A reaction cannot double as confirmation.
3. A subsequent M3 close must cross the frozen pivot. Require the original tick-volume and displacement tests, then a directional M3 gap confirmed on that break or one bar later. A breach of the sweep extreme invalidates the sequence. Missing session minutes stop evaluation. No carry past 05:00 NY.
4. Check news and spread at scan, reaction, structure break and entry decision. Retain the original buffered stop, nearest structural target, 1.5R minimum, sizing and bid/ask simulation. Never use future calendar revisions. Live monitoring and replay use the same evaluator.

The two workflows start at different points in the setup. Compare them by scheduled pair-sessions, qualified setups and fills. Candidate counts alone measure different events. The original holdout has already been examined.

## Reproduce

Use the project Python environment and two empty output directories. The standard command runs the original workflows. Add `--sequential` for Sequential v2.

```powershell
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --rollover --out storage/runtime/original-comparison
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --rollover --sequential --out storage/runtime/sequential-comparison
```
