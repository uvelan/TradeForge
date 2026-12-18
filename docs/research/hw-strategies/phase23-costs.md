# Five-year CRT replay with trading costs

**Phase 2 had the highest return per trade on both feeds.** Taking every Phase 2 and Phase 3 trade earned the most total R with a 0.5 pip allowance, but raised drawdown versus Phase 2 alone. On Exness the additional 45 closes contributed only 0.37R. At one extra pip, Phase 3 reduced the Exness total by 0.78R. The strongest individual combination was Phase 3 on NZDUSD, with only 19 and 11 closes.

The replay covers 18 December 2021 through 17 December 2026 inclusive. The two feeds supplied 804,953,372 quotes across 1,304 FX weekdays per pair. Each feed is a separate estimate of the same strategies. Never add their returns.

## Results across the four pairs

[Summary by pair and strategy](phase23-results/summary.csv) · [Annual returns](phase23-results/annual.csv) · [Trade ledger](phase23-results/fills.csv)

| Feed | Model | Closed | Win rate | Net R | R per trade | Max drawdown R | Profit factor | Positive / active years |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| MetaQuotes | Phase 2 | 25 | 60.0% | +6.66 | +0.266 | 1.13 | 3.72 | 3/4 |
| MetaQuotes | Phase 3 | 76 | 52.6% | +4.15 | +0.055 | 3.79 | 1.31 | 4/5 |
| MetaQuotes | Combined | 101 | 54.5% | +10.81 | +0.107 | 2.79 | 1.68 | 4/5 |
| Exness | Phase 2 | 22 | 68.2% | +3.09 | +0.141 | 3.17 | 1.90 | 4/4 |
| Exness | Phase 3 | 45 | 53.3% | +0.37 | +0.008 | 3.00 | 1.05 | 3/5 |
| Exness | Combined | 67 | 58.2% | +3.47 | +0.052 | 4.46 | 1.33 | 3/5 |

Phase 2 uses D1/H1 CISD with an inversion fair value gap. Phase 3 uses H4/M15/M1 MSS with a fresh child fair value gap and no mandatory SMT. Combined takes the union of the two independent trade streams. It does not require agreement or the app's separate “All phases” filters.

One R equals the initial stop distance per trade. Each fill risks one R before costs, with no compounding. Drawdown uses cumulative closed returns in exit order. Combined has more trades and can use more simultaneous risk. Verified positions peaked at two on each feed. Three MetaQuotes entries and two Exness entries overlapped another position, always on a different pair. Using half risk per signal would halve combined returns to +5.41R and +1.73R. These are historical sums, not account percentage returns.

## Net R by pair

Each cell gives net R followed by the number of verified closes. Figures are rounded after summing.

| Pair | MetaQuotes P2 | MetaQuotes P3 | MetaQuotes combined | Exness P2 | Exness P3 | Exness combined |
|---|---:|---:|---:|---:|---:|---:|
| EURUSD | +2.22 (5) | +1.97 (17) | +4.19 (22) | +1.79 (3) | −0.27 (9) | +1.52 (12) |
| NZDUSD | −0.58 (6) | +4.30 (19) | +3.72 (25) | −0.68 (6) | +3.23 (11) | +2.56 (17) |
| GBPUSD | +1.94 (6) | −1.94 (19) | +0.003 (25) | +0.42 (7) | −3.77 (15) | −3.35 (22) |
| AUDUSD | +3.08 (8) | −0.18 (21) | +2.90 (29) | +1.56 (6) | +1.18 (10) | +2.74 (16) |

## Net R by year ending 17 December

| Year | MetaQuotes P2 | MetaQuotes P3 | MetaQuotes combined | Exness P2 | Exness P3 | Exness combined |
|---|---:|---:|---:|---:|---:|---:|
| 2022 | No trades | +0.56 | +0.56 | No trades | −0.69 | −0.69 |
| 2023 | −1.13 | +1.97 | +0.83 | +0.14 | +1.67 | +1.81 |
| 2024 | +4.60 | +0.16 | +4.75 | +0.36 | −2.64 | −2.28 |
| 2025 | +1.68 | −1.87 | −0.19 | +2.56 | +0.70 | +3.26 |
| 2026 | +1.52 | +3.33 | +4.85 | +0.04 | +1.32 | +1.36 |

The combined result was positive on both feeds in only two of five years. Phase 2 had three simultaneous positive years out of four active years. The final year included just one Phase 2 Exness trade. The same history helped select the strategies and diagnose coverage, so the results need independent validation.

## Cost sensitivity

| Feed | Model | Archived spread | Spread + 0.5 pip | Spread + 1 pip |
|---|---|---:|---:|---:|
| MetaQuotes | Phase 2 | +7.01 | +6.66 | +6.31 |
| MetaQuotes | Phase 3 | +6.75 | +4.15 | +1.55 |
| MetaQuotes | Combined | +13.76 | +10.81 | +7.87 |
| Exness | Phase 2 | +3.40 | +3.09 | +2.79 |
| Exness | Phase 3 | +1.53 | +0.37 | −0.78 |
| Exness | Combined | +4.92 | +3.47 | +2.01 |

Executable bid and ask prices already reflect spreads. Limit fills receive no favorable improvement and stops use the observed executable price. The extra five points per round trip are a modeled execution allowance, deducted once per close before calculating wins, drawdown and R. No historical account statements were available for actual slippage or fees. [Exness Standard](https://www.exness.com/standard-accounts/) lists zero commission. MetaQuotes-Demo also uses a zero commission assumption. No verified trade crossed the 17:00 New York session close, so no overnight financing was applied. See [Exness rollover hours](https://get.exness.help/hc/en-us/articles/4405235684498-Instrument-trading-hours).

The ledger uses integer prices in 0.00001 units and ten points per pip. Gross points already reflect spreads. Net R equals (gross points minus extra points) divided by risk points. Pips and R can have different signs because equal risk implies different position sizes.

## Replay changes and checks

- Daily history accepts the first actual quote within 15 minutes of 17:00 New York. Later pauses and the closing boundary retain a five-minute limit. Five consecutive complete prior sessions are required. No synthetic prices are inserted.
- Missing child candles still end signal and pending entry eligibility. Filled positions follow the parent quote stream to the first stop, target or time exit, subject to the five-minute outage limit. All 13 previously missing Exness exits were verified time exits. Original Phase 3 entries were unchanged.
- On 27 October 2026 MetaQuotes AUDUSD last quoted at 20:54:58.509 UTC before the 20:55 exit threshold. The next quote at 21:01:27.971 was in the next FX session. The unverified fill is excluded. A hypothetical stop at exactly −1R before the extra five points would cost 1.04R, giving +3.11R for Phase 3 and +9.77R combined on that feed. This is a sensitivity, not a bound on loss.
- All 169 fills and 168 exits were checked against the archives. All 30 summary rows reconciled with the ledger and the annual breakdown. Removing the best Phase 3 Exness trade leaves −1.41R. Coverage and trade counts differ materially by feed.

## Reproduce

Run from the repository root with the local verified archives installed. Choose a fresh output directory. The report command writes summary.csv, annual.csv and fills.csv in the parent of the evidence directory. Each measured FX session needs both UTC dates in the manifest. An explicitly unavailable date counts as a gap. A missing date stops the study so an extension archive alone cannot silently omit years.

```powershell
python -m scripts.crt_pair_study storage/crt-five-year/phase23-costs/evidence --broker mt5
python -m scripts.crt_pair_study storage/crt-five-year/phase23-costs/evidence --broker exness
python -m scripts.crt_pair_study storage/crt-five-year/phase23-costs/evidence --report
```

The research screen supports the same dates and pairs. Select the extra 0.5 pip round-trip cost. The default remains spread only. For Phase 2 select D1/H1, CISD and Inversion gap. For Phase 3 select H4/M15, M1, MSS and the third-timeframe FVG. Use the batch report for cross-strategy totals. The source reader checks same-feed manifests in midnight-history, crt-extra-history and the mt-extra or ex-extra folders under crt-five-year. Later captures take precedence on overlapping UTC dates.
