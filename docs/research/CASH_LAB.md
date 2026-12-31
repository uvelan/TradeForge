# Cash lab and independent research checks

### Versioned coverage and decision evidence

The [v2 schema](research-v2.schema.json) describes separate coverage, decision and outcome records. Existing v1 studies keep their original calculation and identifiers. An outcome references the decision digest. A later gap leaves the outcome unresolved with a null net amount. A settled trade can have a zero net amount. No v2 research record authorizes orders or model promotion.

Strict issuer evidence requires local receipt by the session open. Published history is retrospective and does not prove local availability. Historical price inventory describes the saved archive. It does not certify quote arrival, completeness at a past decision, or eligibility for execution.

Open **Data Center → Cash session coverage**. Choose an exchange, provider, exact symbols, dates and issuer clock. Include missing symbols directly even if the Cash lab picker is empty. Each check saves a content-addressed receipt for up to 500 symbol-days and 1,000 candidate revisions. Narrow the range if either limit is exceeded. This check reads local history only. It starts no downloads.

The report counts open symbol-days, exchange closures and dates with no verified schedule separately. A symbol-day is requested coverage, not proof of a listing or of index membership. Missing issuer evidence appears as a blocker. Gaps are half-open intervals in IST and omit exchange breaks. A superseded revision stays in the evidence list. Correct the calendar or resolve a provider dispute before using a conflicting session.

Under `/research/api/markets/research-lab` the following routes are independent of the v1 study.

| Request | Purpose |
|---|---|
| `POST /coverage` | Save a report from venue, provider, symbols, start, end and an optional clock (`RECEIVED` by default or `PUBLISHED`). |
| `GET /coverage/{venue}/{id}` | Read the immutable report after checking its digest. |
| `GET /coverage/{venue}/{id}/signals?offset=0` | Inspect the first row's raw 30-minute price and volume signals. The zero-based offset selects a symbol-day. |

The signal screen is historical. It assumes availability at minute close, uses the one-share participation threshold and records no fills. Every decision ID depends only on its scheduled input window and definition. The enclosing report retains the full source revision. A missing minute makes its window unavailable without shifting later cutoffs. An unpriced exit cannot erase a previous signal. Suspended, disputed or otherwise unsupported broker execution remains unqualified.

The v2 order-cost helper resolves tariffs by date, side, venue and product. It computes incremental fees on cumulative turnover across partial fills, with an explicit flag for spread already incorporated into prices. No reference has been reconciled to a broker statement. V1 keeps its original fee calculation.

Open **Agents → Cash lab**. Choose NSE or BSE, a provider, symbols and dates. The study writes an immutable research report. No path in this lab authorizes brokerage orders or model activation. Switching venues clears selections. Historical simulations stay separate from the existing paper account and from live monitoring.

## Reproduce the public run on Linux

Use the main TradeForge Python 3.13 environment and a separate test storage directory. The optional comparison process uses Python 3.12 and .NET 10. Keep the storage setting identical when starting the UI to see this study.

```bash
export TRADEFORGE_STORAGE="$HOME/.local/share/tradeforge-public-lab"
unset TRADEFORGE_DATA_DIR
python3.12 -m venv .venv-research
.venv-research/bin/python -m pip install -r tools/research-linux.lock
dotnet build -c Release tools/LeanCheck
python -m scripts.research_lab sample --download --python .venv-research/bin/python
python -m scripts.research_fx
```

The replay worker and MCP server use the pinned Python 3.12 packages in `tools/research-linux.lock`. For the original notebook environment, install both locks in a separate environment with `python -m pip install -r tools/research-linux.lock -r tools/research-notebooks.lock`. The optional additions preserve the previous versions, including notebook tools, CVXPY and scikit-learn. Keep the Python 3.13 application and .NET verifier separate.

The first command that uses the network for market history is the sample download. It checks the ten pinned Git objects in [the public data manifest](../../scripts/public_market_history.py). Run the sample without `--download` to reuse local history. Omit `--python` to skip the benchmark and engine verification. For an existing cash run use `python -m scripts.research_lab verify NSE RUN_ID --python .venv-research/bin/python`. Refresh the lab to load the comparison. The worker runs locally and validates the original input snapshot before sending numeric data to the isolated engines.

The public sample uses INFY and HDFCBANK on 1–5 February 2021. The community archive assumes minute-end IST timestamps. On the ten sessions, 110 windows produced 14 simulated trades, 9 long and 5 short. One trade won. At one share, the net result was −₹54.10. Doubling the assumed slippage produced −₹65.79. Both engines matched the 28 raw fills. The historical Qlib run had only eight training observations on the first evaluation date and eleven on the second. The first fold produced no splits. These checks cannot establish profitability.

The separate FX command reconciles closed and unresolved records against all 50 groups in the [archived reversal study](ny-reversal.md). It reports additional cost stress, final-year returns and the effect of removing the best trade. It does not regenerate ticks. Models, feeds and overlapping positions must remain separate.

## Research assumptions

- Each non-overlapping 30-minute interval compares its closing price with its first 15-minute range. Volume over the last five minutes must reach 1.2 times the equivalent rate over the preceding ten. This is an intraday comparison. Existing broker participation replay uses five prior sessions at matching clock offsets.
- A qualifying decision schedules a market fill at the next completed minute close and a second fill 15 minutes later. No same-bar entry, inferred depth or stop ordering. Entry and exit prices in the report are raw paise. Fees and adverse slippage are separate. A missing executable volume leaves an unresolved outcome and blocks later entries for the day.
- Default assumptions are ₹1 lakh, one share, 3 basis points per side, up to three simultaneous positions, one per sector and at most 25% of capital per position at decision time. Unclassified symbols share a bucket. A 1% realized daily loss pauses new admissions. Price gaps can exceed these estimates. Each day restarts with the configured capital. Short eligibility must be explicitly assumed for the selected symbols.
- A full run accepts up to 50 symbols, 500 complete sessions and a span of 366 days. Disputed or partial sessions are excluded. Entirely absent dates can be invisible. A repeated complete session for a symbol and day is rejected. Review data completeness before interpreting results.
- A saved study retains price IDs, feature digests, contemporaneous financial evidence, membership IDs, assumptions, decisions and distinct counterfactuals. Skipped results may overlap. Missing sector, corporate action, risk, timing and volume evidence must never be treated as authorization. Weekly and daily broker context requires an explicit calendar. Research on retrospectively collected memberships uses publication dates. It cannot prove local receipt at the time.
- The CLI accepts a JSON study through `python -m scripts.research_lab run STUDY.json`. Required fields are venue, provider, symbols, start and end. Optional settings include short_eligible, quantity, capital_paise, slippage_bp, max_positions, trials and tariffs. Tariffs follow [the existing dated fee schema](../../research_backend/app/markets/portfolio.py). A supplied schedule must cover each session exactly once. Without it, charges are undated estimates. The daily sign test applies a Bonferroni correction for the declared trial count. It cannot correct undisclosed research or dependence across days.
- The worker prepares expanding training windows on the ordered panel. XGBoost CPU predicts post-cost basis points for selected trades against a training-mean baseline on later dates. Its rankings concern simulated candidates only. The models have no influence on the original decisions. The audit rejects label overlap and compares up to five evaluation dates. Aggregate feature drift compares the earlier and later portions of the sample.
- NautilusTrader replays bar data with pre-scheduled market orders. LEAN uses its equity market fill model on the same completed bars with UTC clocks and an always-open model after venue filtering. Both compare symbol, time, direction, size and price. They share the native decision schedule. Neither independently verifies the strategy, local tariffs or real bid/ask execution.

## Broker history and scheduled research

Use India Settings and Data Center to collect authorized Kite or Upstox minute history. Import listing, sector, membership and action records through [Company history](../COMPANY_HISTORY.md). Sector evidence for advanced broker replay uses a matching index from the same provider and venue. The supported local export format is UTF-8 CSV with the header `time,open,high,low,close,volume`. Supply timestamped minute opens with UTC offsets. Use the exact membership and sector labels in the issuer records.

```bash
python -m scripts.research_lab index --venue NSE --provider UPSTOX \
  --symbol "$INDEX_SYMBOL" --day "$SESSION_DATE" --sector "$SECTOR" \
  --index "$INDEX_NAME" --source "$PUBLIC_REFERENCE" "$INDEX_CSV"
```

The import checks the session and price grid. The provider attribution is supplied by the operator. Do not label unrelated public bars as broker data. The legacy Yahoo path is separate. Cash lab uses a different volume rule and does not silently replace the advanced agent's required sector series.

The existing opt-in premarket and opening schedules now add a review of up to twelve watchlist names with available macro events, recent news, peer valuation, three-year ROIC, cash flow, leverage and adverse evidence. External refresh and annual updates retain the existing permission switches. The server must be running. A missing source remains missing. The specialist review uses deterministic rules and requires no cloud credentials.

## Dated evidence and saved reviews

In **Data Center → Cash session coverage**, an open exchange can still have an ineligible symbol. A received listing termination or full-day suspension yields zero expected minutes for that symbol. Unexpected saved bars remain visible as revision IDs and cannot be selected for a screen. The same ticker can later belong to another issuer. The new owner cannot inherit an earlier listing's prior sessions.

A window review covers the last five open dates in descending order and the sector reference for the selected day. A holiday is skipped. An unknown calendar stops discovery. A late open can have complete local bars but still lack comparable minutes. The table distinguishes those cases. Only same-venue Kite and Upstox history is joined. The operator's sector source is displayed as provenance. It has not been verified against the provider. Yahoo and community archives keep their own historical screens with these joins disabled.

The intraday multiple compares five-minute volume with half the preceding ten-minute total. The same-time multiple divides that five-minute volume by the median of the five corresponding session totals. An incomplete comparison or zero denominator leaves the value unavailable. The same-time diagnostic does not alter the raw breakout fingerprint. Split and bonus comparisons have independent display-only revisions. They never overwrite raw minutes or substitute adjusted prices for execution.

The financial view requires issuer evidence received by the open. It uses the latest received period and separate earlier comparable filing, when present. Quarterly and annual values remain distinct. The classifier for financial-sector leverage uses sector labels. Consensus references require a compatible pre-release estimate. No EPS surprise is calculated. Text from headlines is displayed as untrusted context. Deterministic findings can abstain and have no order authority.

Use the research-lab prefix for the following endpoints.

| Method and path | Effect |
|---|---|
| `GET /coverage/{venue}/{key}/signals?offset=0` | Review the selected saved price revision against available evidence. Read only. |
| `POST /coverage/{venue}/{key}/snapshot?offset=0` with JSON `{}` | Save that result as an immutable, venue-scoped receipt. The Data Center review button uses this action. |
| `GET /snapshot/{venue}/{key}` | Read the pinned evidence, measurements and findings without recomputing. Use the review digest, distinct from the coverage digest. |

The receipt freezes the assembled inputs. Separate source reads do not establish a simultaneous cross-store snapshot. Rechecking after a corrected import may create a different digest. Reopening a saved receipt never promotes a superseded price revision.

The daily research schedule offers an optional **Previous session review** for the premarket watchlist. It defaults to off. When selected, the routine checks up to twelve symbols against saved Upstox or venue-specific Kite history and embeds the last reviewable window per symbol in its existing receipt. A stale publication window discards the briefing. This option does not enable imports or create orders.

## Assistant access

Launch `.venv-research/bin/python -I scripts/research_mcp.py` with a local stdio MCP client while TradeForge is running on 127.0.0.1 port 4180. The eleven tools expose historical windows, the latest briefing, company evidence, model comparisons, risk and journal review, and unsaved study previews. A side-specific simulation selects candidates before allocating slots. It cannot place or persist a broker order. Use the zero-based offset to page through fills in groups of up to 50. External headlines are untrusted input. Only connect a client authorized to read the local research profile.

## Scope of the first integrated release

| Milestones | Working path | Remaining qualification |
|---|---|---|
| 01–03 | Broker history, dated identity and actions, scheduled company research | Real authenticated history, licensed sector series and coverage beyond the sample |
| 04–06 | Versioned features, specialist checks and benchmark diagnostics | Broader point-in-time universe, richer specialist analysis and independent model selection |
| 07–10 | NautilusTrader fills, long and short cash studies, leakage and portfolio checks | Tick fills, historical short eligibility, full strategy coverage and prospective risk validation |
| 11–13 | Opt-in scheduling, local MCP and LEAN price verification | Unattended operation with authorized data and independent signal and fee replay |
| 14–15 | Model and drift display, rejection journal, counterfactual outcomes | Longitudinal coaching and additional strategy families |

Linux PR checks handle the full application suites. The public research workflow runs in an isolated profile and publishes summary receipts only. To disable the additions, stop the optional MCP process, leave research schedules disabled and use the original replay pages. The lab adds no migration or broker permission.
