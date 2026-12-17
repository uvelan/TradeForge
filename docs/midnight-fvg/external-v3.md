# Midnight External v3

V3 inherits the Sequential v2 setup and execution rules. Only the set of target levels changes. Owner strict v1 and Sequential v2 retain their rule identities and their original target logic.

## Target policy fixed before the comparison

Use New York time and MT5 bid prices. For a long consider highs, and for a short consider lows, from the previous completed 17:00–17:00 weekday FX day and the two completed H4 windows 17:00–21:00 and 21:00–01:00 of the current FX day. Monday uses Friday for the daily reference and Sunday evening for H4. The 01:00–05:00 candle is excluded.

A level must be beyond the entry and strictly outside the range from NY midnight through the decision. Exclude any level touched since its source period closed, including a touch on the decision tick. For the daily level, follow quotes from the current FX day open, excluding the intervening closed weekend. Require continuous minute history to verify the level from its source through the decision, allowing only the existing 17:00–17:04 NY rollover exception. A later H4 level can be independently verified if an older source has missing data. Use no synthetic prices.

Take the nearest eligible level. Never skip an eligible target to obtain more reward. No eligible level means no trade. Record the price, time of availability and exclusion reason for each source. Keep the original 1.5R minimum, 20-pip stop limit, 0.5-pip buffer, 0.5% risk budget, size rounding, spread and quote-age limits, calendar checks, volume, displacement, activation delay, pending cancellations, and exits. Check actual bid/ask availability through the simulated execution.

## Reproduction

Run these from the project root with the verified tick archive and unused output directories.

```powershell
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --rollover --out storage/runtime/owner-v1
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --sequential --out storage/runtime/sequential-v2
python -m scripts.midnight_backtest --data storage/midnight-fvg-quotes-v1 --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-restored.json --external --out storage/runtime/external-v3
```

The December 2025–November 2026 period and the later December 1–16 sample were previously examined. The comparison is retrospective and supplies no independent out-of-sample validation.
