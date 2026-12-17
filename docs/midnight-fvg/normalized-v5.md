# Midnight V5 · verified prior days and relative volume

V5 is the `normalized` historical workflow. Its configuration derives from V4. A completed M15 context precedes a sweep, then the strategy waits for a later M3 close through the frozen pivot. V5 retains V4 timing, bias, displacement, invalidation, gap, target, quote, sizing and execution checks. The live monitor and previous saved strategy definitions are unchanged.

## Prior FX day

Use only the same broker, symbol and preceding 17:00–17:00 New York day. The first five minutes keep the original rollover exception. Every later minute must be observed. A Monday session uses the day ending Friday. The closure between Friday and Sunday never contributes observations.

The verifier checks the monthly sources and daily tick hashes. It requires at least 1,000 overlapping M1 bars and exact agreement in timestamp, bid OHLC and count on every overlap. A conflict or insufficient overlap disables supplemental bars for the entire prior day. With MT5 native bid candles the count is the first quote of each minute plus subsequent bid changes. This conversion is confined to checking broker bars. For the Dukascopy archive, candle count means recorded quote updates. Its separate M1 mirror stores New York clock labels with a UTC suffix. Convert those wall labels using New York daylight-saving rules before checking the overlap.

Only validated, positive-count, nonoverlapping bars inside the prior day may be added. Recheck all 1,435 required minutes after merging, with no invented prices. A partial reconstruction cannot provide D1 levels. Never insert supplemental bars into the current signal, H4 or execution streams. The verified-minute file binds the source hashes, quote manifest and per-session evidence. V5 replays require its original digest. A change invalidates the V5 archive until regenerated.

## Volume

Preserve the existing requirement for the break candle's tick count to exceed the median of the preceding 20 M3 candles. Also compare that count with the same three-minute New York interval for the same broker and pair on the preceding 20 weekdays. Use only complete observed M3 intervals. Require at least ten usable observations and a ratio strictly greater than 1.0. Equality or insufficient history blocks the setup. The current date never enters its own reference set.

## Reproduce from the local cache

The study used [Dukascopy tick data mirrored by expected-value](https://huggingface.co/datasets/expected-value/dukascopy-ticks) and [the loppy03 archive](https://huggingface.co/datasets/loppy03/fx-ticks-dukascopy) for the separate bid candles. Both are third-party mirrors. Their saved repository metadata records the revision and LFS hashes. The study cache stores the two indexes as `expected-value.json` and `loppy03.json` and the files in their original paths under each owner. The native MT5 M1 captures are stored as `AUDUSD-mt5.parquet` and `GBPUSD-mt5.parquet`. The Exness archive is tick-only.

```powershell
$cache = 'storage/runtime/midnight-v5-20261216'
$history = 'storage/midnight-history'
python -m scripts.midnight_compare --v5 --data "$history/brokers-mt5" --start 2021-01-01 --end 2026-12-16 --out "$cache/repeat-mt5"
python -m scripts.midnight_compare --v5 --data "$history/exness" --start 2021-01-01 --end 2026-12-16 --out "$cache/repeat-exness"
python -m scripts.midnight_compare --v5 --data "$history/dukascopy" --start 2021-01-01 --end 2026-08-31 --out "$cache/repeat-dukascopy"
```

Use empty repeat directories. To rebuild Dukascopy separately from source, create a fresh archive and copy the frozen calendar before running the comparison.

```powershell
python -m scripts.midnight_dukascopy $cache "$cache/rebuild" --start 2021-01-01 --end 2026-08-31
python -m scripts.midnight_verify_m1 $cache "$cache/rebuild" --start 2021-01-01 --end 2026-08-31
Copy-Item -LiteralPath "$history/dukascopy/calendar.json" -Destination "$cache/rebuild/calendar.json"
```

The app discovers the default `comparison-v5` receipts for the three archives. Select Midnight v5 in Workflow and choose the broker in Research inputs. An explicit date beyond a broker's archive remains unavailable. Prior-day coverage and the breakout's historical volume reference are visible in the replay.
