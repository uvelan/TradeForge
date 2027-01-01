# Gross entry studies

These offline diagnostics use the archives described in [Entry holdouts](ENTRY_HOLDOUTS.md). There is no order or model promotion path. Keep inputs and ledgers private. Before scoring, freeze the full universe, calendars, exact code, archive digests, chosen arm and comparator for each venue. Report prior research overlap, exclusions and failed confirmation tests.

## India

Call `scripts.india_gross_study.compare(venue, calendar, tape, start, symbols=names)` on one venue at a time. Include the full expected symbol list, known missing dates and enough prior dates to warm up the original pullback and reclaim controls. Each new arm makes at most one selection per day. The price filters use completed data at the signal and are identical for both slippage settings. The existing book checks actual capacity at the simulated execution price.

- Recovery requires a positive last candle and change with at least normal recent volume. The stock must lag its peers and decline by at least twice the estimated round-trip drag over five minutes. The peer median one-minute change must be nonnegative. The stock must remain below its volume-weighted average by at least one round trip.
- Leader uses the same recovery candle within a relative uptrend above a rising volume-weighted average after a five-minute pullback.
- Peer statistics use at least five **other** eligible stocks at that minute. The earliest opportunity wins. Ties within a minute use the largest cost-adjusted relative move and then the symbol. Check `peer_slots` by date. A venue without peer coverage cannot support inference.

The new reports use `gross` for unadjusted exit open less entry close in paise. The earlier book's gross after adverse fills is preserved as `after_slip`. Check unresolved positions and loss-inclusive peaks separately. Compare against `combined` on the same calendar. Do not aggregate venues.

## Forex

Call `scripts.fx_gross_study.month(folder, "2024-01", receipts)` with the four frozen ZIP digests keyed by filename. The existing strict retest supplies the actual indices of filled quotes to an optional callback. Entry selection reads only quality and pre-execution features.

- Screen retains all decision-quality signals.
- Resume uses prior directional progress of at least the recent mean range from minute −30 to −5, a retracement from −15 to −5 and renewed progress in the latest five minutes. It requires a positive signed impulse and a gap no larger than the recent mean range.
- Expansion tests alignment across three horizons with above-normal tick activity.

Gross in cents is the signed midpoint move at the actual entry and exit quotes. Subtract the sum of the entry and exit half-spreads, adverse points and commission to reconcile net. A price discontinuity can cross a stop before the next observed quote. Daily decisions and execution timing always follow the net simulation. Gross measures the move captured conditional on those fills. It cannot establish fills in a frictionless market.

## Evaluation

Concatenate monthly ledgers for the same arm and delay. Use the chronological union of covered dates, including observed quiet days. Retain missing and incomplete counts. For India use all scheduled dates. Call `scripts.gross_comparison.paired(dates, trades, control)`. Drawdown uses realized net at each grouped exit. Ten thousand seeded date resamples compare the ratio of total gross to total fills across arms, excluding resamples with an empty denominator and reporting that count. Days with no trades remain in the sampling frame. The interval is descriptive and assumes independent dates. It does not reconstruct cumulative risk paths or adjust for repeated exploration.

Run `python -m pytest -q research_backend/tests/test_gross_entries.py` for regression coverage.
