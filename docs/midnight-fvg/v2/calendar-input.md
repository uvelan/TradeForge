# Calendar inputs and replay

The CLI, API and operator replay use `research_backend/app/midnight_calendar.py`. The approved historical population and archive acceptance criteria are in [calendar-protocol.md](calendar-protocol.md). A synthetic end-to-end test writes [these CLI, HTTP and fresh-process journal readbacks](fixture-calendar-replay.json).

## Replay a receipt

Use the case's `replay` link from `candidates.jsonl`, or append `&run=<receipt.run.id>` to a Midnight replay link. The HTTP equivalent is `GET /api/midnight/GBPUSD/2026-06-12/strict?at=<utc_epoch>&run=<id>`. `GET /api/midnight/runs` lists approved pins. Both GET and operator POST accept the same pin. A saved decision and its journal entry retain this run. An original link without a run always uses the legacy calendar-unknown interpretation. An unavailable or changed pinned manifest returns HTTP 409, including after process restart.

The API reads approved normalized manifests from `docs/midnight-fvg/v2/calendars/*.json`. `TRADEFORGE_MIDNIGHT_CALENDARS` may designate another archive directory. Retain each revision under a unique file name. `TRADEFORGE_MIDNIGHT_QUOTES` sets the on-disk quote directory. The API uses the original frozen quote manifest in `docs/midnight-fvg/manifest.json`. File paths supplied by browser clients are never used as calendar inputs.

## Reproduce the two runs

Run from the worktree at the recorded freeze commit. Set `$freeze`, `$quotes` and `$calendar` to the recorded full code SHA, local verified quote archive, and approved manifest path. Each output directory must be empty or new. The controls below preserve all frozen rule parameters and use the original quote manifest.

```powershell
python -m scripts.midnight_backtest --v2 --code-sha $freeze --data $quotes --manifest docs/midnight-fvg/manifest.json --out storage/repro-v2/control
python -m scripts.midnight_backtest --calendar $calendar --code-sha $freeze --data $quotes --manifest docs/midnight-fvg/manifest.json --out storage/repro-v2/calendar
```

The receipt records the code commit, SHA-256 of the quote manifest and rules files, SHA-256 of the supplied calendar bytes, and SHA-256 of its UTF-8 JSON serialization with sorted object keys and no spacing. Preserve array order. The run ID hashes this canonical object with keys `version`, `quote_manifest_sha256`, `rules_sha256`, `calendar_sha256` and `normalized_sha256`, in sorted-key order. The version is 2. The control uses JSON null for both calendar digests. Execute and review on the receipt's code revision.

## Manifest schema

The top-level JSON object requires `schema: 1`, the frozen `taxonomy` label, and three arrays.

| Array | Required fields | Meaning |
| --- | --- | --- |
| sources | id, url, sha256, retrieved_utc, timezone | Retained source locator, original-byte digest, offset-aware acquisition time, and original IANA timezone. The historical normalizer includes original URL, CDX digest, week and archive capture time in `published`. |
| coverage | id, currency, source, published, start, end, complete | Latest visible version of the same currency/ID certifies its half-open UTC interval only when complete. The certificate concerns the entire frozen event population. |
| events | id, currency, source, published, at, title, impact, status | Latest visible version of the same currency/ID gives the scheduled instant. Impact is `high` or `other`. Status is `scheduled` or `cancelled`. |

All integer timestamps are UTC seconds. A revision takes effect when `published <= cutoff`. Rescheduling and cancellation never rewrite an earlier view. A known high-impact scheduled event inside either endpoint of the inclusive ±30-minute window gives NEWS_BLACKOUT. PASS requires complete coverage of every second, for both currencies, with no such event. Remaining intervals are UNKNOWN_CALENDAR. Adjacent half-open certificates may jointly cover the full window. An order already filled follows its original position management policy. A pending strict order can enter blackout between ticks. The calendar deadline applies at the actual second, ordered with quote freshness, fill and session events.

## Read the output

- `sessions.jsonl` covers every scheduled pair-day for both workflows, including missing quote partitions. Each strict row records disjoint UTC calendar intervals with source IDs and exact seconds in each state.
- `candidates.jsonl` records the stable mechanical case ID, run-scoped session, partition SHA, rule configuration hash, cutoff-visible scan and decision provenance, gates, lifecycle and replay. Event sources resolve through the approved manifest.
- `orders.jsonl`, `fills.jsonl` and `exits.jsonl` join by run ID, case ID and order ID. Their event times include millisecond execution, quote row/side where applicable, and a frozen replay link.
- `calendar-coverage.json` gives strict session completeness, cleared, blocked and unknown seconds, gate outcomes and first blockers by pair and split. Fully unknown, partially unknown, any-clear and any-blackout counts are labelled separately. The latter measures may overlap.
- `metrics.json` gives both workflows by pair, direction and split. `workflow-splits.json` combines both pairs and directions, sorts realized R by exit millisecond and case ID for drawdown, and lists candidates, orders, fills and closed observations. A null return has zero closed observations. A null profit factor has zero gross losses. The reference day is separate; the holdout has previously been examined.
- `receipt.json` hashes every output listed above. Unprefixed original-v1 case IDs are preserved. Use the run pin with a case ID to refer to a specific result.

Run `python -m pytest research_backend/tests/test_midnight_calendar_wiring.py -q` for the artificial quote/calendar proof. Set `TRADEFORGE_CALENDAR_FIXTURE_RECEIPT` to an output path to regenerate its readbacks. The test runs both calendar choices through the actual CLI and HTTP handler. It saves a pass, opens a fresh process against the persisted journal, adds another approved calendar and reopens the original link, checking its digest and write counts.
