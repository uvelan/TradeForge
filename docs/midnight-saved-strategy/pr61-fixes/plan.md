# Trade Plan invalidation and generated text

The owner links open the seeded databases used for the two-process API checks on implementation `d566c7384c02d7c3e5b05ab574dc63a6c96cfa6b`. Chromium followed the saved plan back to cutoff 1780899120 and opened the historical rejection at cutoff 1780900560.

| Scenario | Result |
|---|---|
| [Saved short plan from synthetic quotes](http://127.0.0.1:4211/?plan=TD-CCA38F34BAF0&plan_version=1) | Source entry 1.33040. Saved operator entry 1.33039. The original M3 bid close must be strictly above the 1.33076 far gap edge or the 1.33100 sweep extreme. The buffered protective stop is 1.33105. An invalidation cancels a pending limit or exits an open short at the next executable ask, subject to stop and target precedence. [Source, saved plan and restarted replay](restart-fixture.json) |
| [Historical June 8 rejection](http://127.0.0.1:4212/?midnight=GBPUSD/2026-06-08/strict&case=9943bf8fd1e2e68f4cf1&at=1780900560&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad&strategy=ST-3c6a10f15ab8454daf9f85ac4023efad&version=1&strategy_run=46143e7e793460bbcc6ecded0990e22730d8d519fb5544ceec1d11e5ccfd76be) | The nearest target offered 18 points of reward for 44 points of risk. The draft endpoint returned HTTP 409. The business tables had zero rows before and after the run, draft attempt and process restart. [Real quote readback](restart-historical.json) |
| Synthetic reversal long | Case `4faea11e6a130de8681c` qualified on its own generated quote sequence. The M3 bid close must be strictly below 1.33094 or 1.33020. The buffered stop is 1.33015. Directional tests exercise the frozen simulator at each boundary and one point beyond it for pending and open cases. The baseline test checks its arm-extreme stop and fixed 2R policy. [Regression tests](../../../research_backend/tests/test_midnight_plan_thesis_and_utf8.py) |

The [reviewed API response](plan-before.json) contains only the protective stop in the invalidation field and shows the corrupted generated separators. The [corrected API response](plan-after.json) includes both structural levels, management and the original stop. Each response came from a separately extracted Git revision and isolated HTTP server. The receipts include the run ID and all input hashes.

The corrected journal begins with **Forex Intraday Trading — Master Learning Journal**. Journal entry headings use a middle dot, review export events use an em dash, and new fixture plans are titled **Midnight FVG · Owner strict**. The export preserved the operator text **先に確認 — vérifier · मूल्य €** in the UTF-8 Markdown and the decoded JSON. Existing plan versions, source records, journal entry text and exported ZIPs retain their stored bytes.

## Reproduce

Run these commands at the repository root. Use separate empty storage directories for each invocation. The fixture generator creates synthetic quotes. The historical run requires the original MetaQuotes-Demo archive.

```powershell
python docs/midnight-saved-strategy/pr61-fixes/capture_plan_review.py cc9b43651ee0bb94365efee64f1ce92a3b1ebbb3 before.json
python docs/midnight-saved-strategy/pr61-fixes/capture_plan_review.py d566c7384c02d7c3e5b05ab574dc63a6c96cfa6b after.json
python -m pytest -q research_backend/tests/test_midnight_plan_thesis_and_utf8.py research_backend/tests/test_midnight_strategy_plan.py
$quotes = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
python -m scripts.verify_saved_midnight_plan --mode fixture --storage "$env:TEMP/plan-fixture-verify" --data $quotes --out fixture.json
python -m scripts.verify_saved_midnight_plan --mode historical --storage "$env:TEMP/plan-real-verify" --data $quotes --out historical.json
```

The six focused regressions all failed on the reviewed code. They passed after correction. The broader run covering the planner, chart snapshots, paper ledger, historical packages, journal, review integrity and decision reviews passed all 38 tests. Fresh source evidence is captured once at explicit save. Revising operator levels or notes leaves the original separate, and retrying the first save returns the same plan.
