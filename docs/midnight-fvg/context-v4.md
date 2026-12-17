# Midnight Context First v4

The comparison uses the identical AUDUSD and GBPUSD MT5 bid/ask archive, coverage checks, cutoff-visible weekly schedule and New York sessions as the previous extended run. V1 is Owner strict, v2 is Sequential, and v3 is External with the 3.1 timing correction. The earlier v3 timing control is an audit row only.

## Rules fixed before the v4 run

1. A completed M15 candle must reject a previously confirmed, same-direction M15 fair value gap on its first touch. The M15 bar must close back beyond the near edge. Calendar, spread and quote freshness must pass at that close. Context is valid for the next five M3 candles only. An intervening M3 close beyond the gap's far edge retires it. The 01:45–02:00 context can first be used at 02:00 NY.
2. A later M3 bar must sweep and reclaim the nearest named level, with completed H1 direction in agreement. Check the scan and sweep close separately. Freeze an unbroken opposing pivot at the sweep close. Only one admitted sweep may use a context. A sweep cannot establish its own M15 context.
3. A subsequent M3 close must break the pivot. Even a one-point wick beyond the sweep extreme invalidates the setup before pricing. Keep v3.1 tick volume, impulse, directional M3 gap, stop buffer, nearest untouched external D1/H4 level, minimum 1.5R, 0.5% risk budget, size, maximum risk, spread and time checks. The setup must have enough time to confirm before 05:00. Once admitted, the sweep can await confirmation beyond the context window.
4. Pending limits, quote age, news, invalidation, maximum progress, gap censoring, and exits follow the original structural simulator. No live orders.

Run the comparison with the verified archive and a fresh output directory.

```powershell
python -m scripts.midnight_compare --start 2024-01-01 --end 2026-12-16 --out storage/midnight-history/comparison-v4
```

Market Terminal reads the v4 comparison alongside the previous comparison. The same setup may produce different candidate counts because v4 filters for context before admitting a sweep. Compare scheduled sessions, armed setups, qualified orders, fills and exits. These dates have been studied before.
