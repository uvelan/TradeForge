# Saved Midnight FVG strategy

To see the same reference price on a chart, open **Market Terminal → Indicators & layers → Indicator library**, search for **New York Midnight Open**, and enable it. On M1 through H1 the dashed line marks the opening price at 00:00 in New York. Each day has its own line. A missing opening candle or an unknown broker clock leaves the level blank. This overlay is read-only and can be used with either saved workflow.

Open **Strategy Builder → Midnight FVG**, keep **Owner strict**, and save the version. Choose GBPUSD or AUDUSD, set the New York session date, and select **Run saved strategy**. Inspect a case to see its first failed rule, prior checks, and the evidence available at that candle. **Open decision candle in Market Terminal** carries the saved strategy version, run, case, input digest and cutoff. **Chart baseline** uses the fixed-2R policy. Changing the workflow or calendar and saving creates a new version.

| Owner check | What to look for |
|---|---|
| [Real June 8 rejection](http://127.0.0.1:4615/?midnight=GBPUSD/2026-06-08/strict&case=9943bf8fd1e2e68f4cf1&at=1780900560&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad&strategy=ST-839ab721fe5648b886dd88ff51f29fe4&version=1&strategy_run=f5ff375e529504294d3cb3fc14e54ddaf6485f44599b30d1ed2fe79adb2c57b4) | At 02:36 NY / 12:06 IST, the nearest target offers 18 points against 44 points of risk, or 0.4091R. Strict requires 1.5R. Move back one candle to watch the plan disappear. [API readback after restart](historical-owner.json) · [Decision screenshot](browser/historical-june8-rejection.png) |
| [Saved Trade Plan from synthetic strict qualification](http://127.0.0.1:4616/?plan=TD-DD7975ADB0F6&plan_version=1) | The strategy proposed 1.33040 / 1.33105 / 1.32912. The operator saved 1.33039 as entry. Follow **Reopen strategy decision candle** to case `46784a119dd5b99fd057` at 02:12 NY / 11:42 IST. [Draft and persisted readbacks](fixture-owner.json) · [Chromium saved-plan example](browser/fixture-saved-plan.png) |

The live links address two isolated previews on the owner's machine. GitHub hosts the readbacks and screenshots. Identifiers for freshly created strategies and plans are local to the database that created them. The verification commands below generate new locators on another machine. Each fixture result uses generated bid/ask ticks and is labelled separately from historical market evidence.

## What the saved version runs

| Stage | Integration |
|---|---|
| List, validate and save | `StrategyBuilder.tsx` lists `/research/api/strategies/v1/templates`. Schema 3 dispatches `MIDNIGHT_FVG_V1` in `strategy_definitions.py` to `strategy_midnight.py`. The usual validate, create, revision and history routes store the normalized definition in the existing append-only strategy version table. [Legacy definitions and fingerprints](legacy-fingerprints.json) |
| Evaluate | `MidnightStrategyEvaluation` submits the selected version, pair and day to `/strategies/v1/{id}/midnight-runs`. The typed session evaluates through the frozen batch evaluator, detector, calendar, risk planner and bid/ask simulator. The generic historical worker continues to serve its existing strategies. Each saved run binds the version fingerprint, quote manifest, rules hash, calendar mode/digest, authority, pair and New York date. |
| Inspect and replay | The full session result lists candidates. The inspector loads the separate cutoff endpoint. Market Terminal resolves the strategy-bound locator, re-evaluates closed bars at the requested time and checks the returned identity. Candidates with a formal entry decision open at that decision. An arm rejected later opens when the rejection became knowable. NY and IST are displayed together. |
| Plan and reopen | An explicit **Create Trade Plan** fetches a draft for the exact qualified cutoff. The existing Trade Plan form saves via `POST /research/api/trades`. A unique run/case/cutoff association persists the original prices alongside the operator's versioned plan. Repeating the same save returns the existing plan. Journal/plan history reopens its evidence link. Running or browsing the backtest writes no plans, journal entries or orders. |

The capability binds H1 bias, M15 context and M3 triggers to historical MT5 bid/ask data. Replay authority is `HISTORICAL_SIMULATION` for both variants. The quote archive models availability at quote time, a 1 ms activation delay, native bid/ask spread, zero extra slippage and zero modeled commission. Historical book depth, order arrival at a broker and actual fills are unavailable. Frozen constants remain visible in the saved version. [Merged protocol](../midnight-fvg/protocol.md) · [Rule identity and thresholds](../../research_backend/app/midnight_rules.json)

## Historical parity

I regenerated both frozen reference-engine runs from the original MetaQuotes-Demo partitions. All eight output file hashes and the receipt bytes for each run matched the published references. A separate HTTP driver saved four strategy configurations and executed 522 pair-sessions per configuration. It compared every field of each reference session and case using canonical JSON at native precision. This includes integer prices, source bars, gate states, timestamped lifecycle, quote sides and rows, and realized R. The comparison keyed each case by original ID within its variant and pinned inputs. The run/session and run/case hash indexes retain every comparison. [Parity counts, group breakdowns, input and output hashes](parity/parity.json)

| Saved configuration | Sessions | Candidates | Orders / closes | Result |
|---|---:|---:|---:|---|
| Owner strict / archived | 522 | 1,895 | 0 / 0 | 957 calendar clears, 36 blackouts, 902 unknowns, 22 arms and one rejected structural plan. Return metrics unavailable. [Cases](parity/strict-approved-cases.jsonl) · [Sessions](parity/strict-approved-sessions.jsonl) |
| Owner strict / absent | 522 | 1,895 | 0 / 0 | All 1,895 candidates blocked on missing calendar evidence. [Cases](parity/strict-control-cases.jsonl) · [Sessions](parity/strict-control-sessions.jsonl) |
| Chart baseline / archived | 522 | 1,893 | 110 / 93 | Previously examined holdout had 28 closes, 10 wins, 18 losses and **−1.034739587R**. [Cases](parity/baseline-approved-cases.jsonl) · [Sessions](parity/baseline-approved-sessions.jsonl) |
| Chart baseline / absent | 522 | 1,893 | 110 / 93 | Same baseline outcomes with the absent-calendar input pin. [Cases](parity/baseline-control-cases.jsonl) · [Sessions](parity/baseline-control-sessions.jsonl) |

All four comparisons had zero duplicate, missing, extra or mismatched cases. Session index rows contain symbol, New York date, saved run ID and frozen-field SHA-256. Case index rows contain saved run ID, case ID and frozen-field SHA-256. The [fresh reference sample readbacks](reference-samples.json) cover all five June 12 candidate rejections on the [three original drawings](../midnight-fvg/v2/june-12-originals/README.md). Their feeds are FP Markets and OANDA. The mechanical prices use MetaQuotes-Demo. June 12 remains a separate known reference day. The development-only AUDUSD time exit `766437cb803737321849` retains the quoted 5.092 s delay and −0.41333R. Applying a strict five-second deadline leaves that exit unresolved.

## Replicate

Use the locked Python and frontend environments, the complete Git history, and the original local quote archive. Study dates, partition and calendar provenance are pinned in the [quote manifest](../midnight-fvg/manifest.json) and [calendar acquisition record](../midnight-fvg/v2/provenance/README.md). The reference CLI verifies the evaluator source against the frozen commit.

```powershell
$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
$root = Join-Path $env:TEMP ('tf-saved-' + [guid]::NewGuid())
$ref = Join-Path $root 'reference'
$out = Join-Path $root 'evidence'
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
$freeze = 'c68ebf0b49e0edce97ee504a6fe1c556bab716d7'
& $py -m scripts.midnight_backtest --v2 --code-sha $freeze --data $q --manifest docs/midnight-fvg/manifest.json --out "$ref/control"
& $py -m scripts.midnight_backtest --v2 --code-sha $freeze --data $q --manifest docs/midnight-fvg/manifest.json --calendar docs/midnight-fvg/v2/calendars/ff-weekly.json --out "$ref/approved"
& $py -m scripts.verify_saved_midnight --data $q --reference $ref --out "$out/parity" --storage "$root/parity-db"
& $py -m scripts.verify_saved_midnight_samples --data $q --storage "$root/parity-db" --parity "$out/parity" --out "$out/reference-samples.json"
& $py -m scripts.verify_saved_midnight_plan --mode historical --data $q --storage "$root/historical" --out "$out/historical-owner.json"
& $py -m scripts.verify_saved_midnight_plan --mode fixture --data $q --storage "$root/fixture" --out "$out/fixture-owner.json"
& $py scripts/verify_midnight_operator.py --repo . --mode after --data $q --out "$out/operator-http.json"
& $py scripts/verify_midnight_manual.py --repo . --mode after --data $q --out "$out/operator-browser"
```

The API driver reopens the same database in a second server process. For an automated Chromium run, execute the standalone browser driver in the linked checks. To inspect the seeded plans interactively, run an API and Vite preview for each database using the frontend's `e2e/vite.config.ts` and separate loopback ports. Set `TRADEFORGE_STORAGE` to its storage directory and `TRADEFORGE_DATA_DIR` to its `research` subdirectory. Set `TRADEFORGE_MIDNIGHT_QUOTES` to the original archive for historical runs, or to the fixture's `fixture-quotes` directory with `TRADEFORGE_MIDNIGHT_STRATEGY_MANIFEST` pointing to its `manifest.json`. The fixture directory is created by the fixture acceptance command above. [Browser and backend checks](checks.md) · [Blind reviewer lock](review-lock.md) · [Independent findings](review.md)
