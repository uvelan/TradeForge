# Inspect the GBP GDP decision

Open the January 15, 2026 GBP/USD strict replay at 02:03 New York, or 07:03 UTC. The calendar gate is evaluated at the selected decision’s own timestamp. The provenance disclosure shows the archived weekly source and the manifest digest. Switch Research inputs to the original v1 run to see its historical calendar-unknown result at the same candle.

| Evidence | Original v1 | Pinned weekly calendar |
|---|---|---|
| Chart | [Before](before/GBPUSD-2026-01-15.png) | [After](after/GBPUSD-2026-01-15.png) |
| API response and on-screen text | [Before](before/GBPUSD-2026-01-15.json) | [After](after/GBPUSD-2026-01-15.json) |
| Journal and order write counts | [Before](before/calendar-writes.json) | [After](after/calendar-writes.json) |

The independently inspected January 13 XML scheduled GBP GDP at 07:00 UTC. Its impact was High. The exclusion extends through 07:30:00 UTC inclusive. AUD/USD does not include GBP and provides the same-minute currency control. The two calendar modes and the chart evidence can be reproduced on the owner’s machine. [Blind prediction](../review/january-lock.md) · [Historical HTTP readbacks](../historical-calendar-http.json) · [Source ledger](../provenance/README.md)

```powershell
python scripts/verify_midnight_manual.py --repo . --data $env:TRADEFORGE_MIDNIGHT_QUOTES --mode after --calendar --out fresh-calendar-panel
```
