# Reopen the oldest historical run

The browser started in a reloaded Strategy Builder with 101 saved MetaQuotes-Demo runs on a single version. On the reviewed head it displayed 50. The largest legacy API response contained 100. The omitted run still returned HTTP 200 by ID. [Reviewed browser receipt](reviewed-browser.json) · [Original IDs](reviewed-seed.json)

On `648913f`, Chromium opened version 1 and used **Older runs** twice. The pages held 50, 50 and 1. The final page showed **End of saved runs**. Selecting the oldest run restored GBP/USD and the New York date June 8, 2026. [Final page screenshot](history-final-page.png) · [Seeded run IDs and original oldest ID](seed.json)

**Open decision candle in Market Terminal** reopened case `9943bf8fd1e2e68f4cf1` at epoch `1780900560`. The historical short failed the 1.5R reward requirement. [Reopened candle screenshot](history-reopened-candle.png) · [Exact locator, page sizes and request counts](browser-history.json)

A second test recovered from an injected HTTP 503 with **Retry saved runs**. It delayed history, run-open and evaluation responses to confirm that returning to a different version keeps the selected version’s results. [Race and retry readback](history-race.json)

Browsing and reopening issued zero write requests and preserved all six table counts. The database contained 101 runs before and after browsing. [Database counts](writes.json) · [Commands, source SHA, inputs and frontend checks](verification.json)

```powershell
$py = 'K:/Projects/TradeForge/.venv/Scripts/python.exe'
$q = 'K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1'
& $py -m scripts.verify_midnight_run_history --data $q --out (Join-Path $env:TEMP ('pr61-history-' + [guid]::NewGuid()))
```
