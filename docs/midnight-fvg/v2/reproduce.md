# Reproduce the two historical workflows

Both runs use the same frozen rules, original manifest and native bid/ask tick ordering. The control omits the calendar. The approved run supplies the normalized weekly archive. Use new, empty directories for every rerun. The receipt pins the exact source commit and byte hashes. The CLI rejects runtime source changes relative to that commit. Research and review use temporary output directories and never write to the operator journal.

Install the repository’s locked Python environment. Restore the local [original quote archive](../manifest.json) from the same feed. The owner’s original source is `K:\Projects\TradeForge\storage\midnight-fvg-quotes-v1`. Git contains the shareable chart evidence and derived event ledgers. Hashes in the original archive manifest authenticate the market data and quote order. The raw vendor calendars can be fetched separately. [Calendar acquisition commands](provenance/README.md)

```powershell
$quotes = 'K:\Projects\TradeForge\storage\midnight-fvg-quotes-v1'
$manifest = 'docs/midnight-fvg/manifest.json'
$calendar = 'docs/midnight-fvg/v2/calendars/ff-weekly.json'
$freeze = (Get-Content docs/midnight-fvg/v2/approved/receipt.json -Raw | ConvertFrom-Json).code_sha
$out = Join-Path $env:TEMP ('tf-midnight-v2-' + [guid]::NewGuid())
python -m scripts.midnight_backtest --v2 --code-sha $freeze --data $quotes --manifest $manifest --out "$out/control"
python -m scripts.midnight_backtest --v2 --code-sha $freeze --data $quotes --manifest $manifest --calendar $calendar --out "$out/approved"
python -m scripts.verify_midnight_control docs/midnight-fvg/run-v1 "$out/control" "$out/approved" "$out/control-reconciliation.json"
python -m scripts.verify_midnight_calendar $quotes docs/midnight-fvg/v2/calendars "$out/approved" "$out/historical-calendar-http.json"
python docs/midnight-fvg/v2/review/audit_run.py "$out/approved" $quotes
Get-FileHash "$out/control/receipt.json",docs/midnight-fvg/v2/control/receipt.json
Get-FileHash "$out/approved/receipt.json",docs/midnight-fvg/v2/approved/receipt.json
```

Each pair of receipt hashes must agree. The receipts contain a separate hash for each ledger. `verify_midnight_control` compares every original v1 field and event against the control. It then compares all baseline candidates across v2 runs, including plans, source references, event order and P&L. A run-scoped link or session identifier includes the new input digest.

## Replay an individual decision

The `replay` field in each JSONL record is a local TradeForge URL path. Open it at the origin where the PR checkout is running. The normal development configuration uses port 4180. The owner’s isolated PR preview for this review uses port 4187 and its own journal. The new run selector exposes the calendar digest. Rewinding updates visible schedule versions and quote events. Existing v1 links reopen the original calendar-unknown inputs. The journal and chart verification drivers exercise paper actions only in isolated test storage. [Inputs and API contract](calendar-input.md) · [Operator proofs and rerun commands](operator/README.md)

## Time and price conventions

Epoch seconds describe the decision boundary. Quote execution events additionally carry integer milliseconds, quote side and partition row index. Prices in plans are integer points of 0.00001. The scan uses New York time, including daylight saving time. TradeForge replays the original MetaQuotes-Demo archive. Historical book depth, queue position, order arrival, commissions and broker-confirmed fills are unavailable. See the original protocol for the 1 ms activation latency and other fixed assumptions. [Frozen protocol](../protocol.md)
