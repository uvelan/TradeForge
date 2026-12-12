# Independent review of the frozen plan export and terminal handoff

**Verdict: passed on [c42b379](https://github.com/uvelan/TradeForge/commit/c42b379011459b36029fe1770b69fd212e67de41).** Both reported cases were independently reproduced on [8abcb3a](https://github.com/uvelan/TradeForge/commit/8abcb3a82e729369e852887a12a49012d49afefa) and verified again on the committed correction. The receipt comparison passed.

The [reviewed run](before.json) and [corrected run](after.json) use the same original [EURUSD/GBPUSD M1 receipt](../../mt5-time-review/independent/tradeforge-independent-legacy-61.json). Its SHA-256 is `44a899784246212fd5e79ebc932034539cbe7656083d3353b609899592c2a362`. The fixture's December 9 confirmation candle opens at 12:29 on the native chart and 10:29 UTC. It closes at 10:30 UTC. The confirmation first became knowable at 10:30:09 UTC.

| Public API or Chromium check | Reviewed `8abcb3a` | Corrected [`c42b379`](https://github.com/uvelan/TradeForge/commit/c42b379011459b36029fe1770b69fd212e67de41) |
| --- | --- | --- |
| Snapshot cites confirmation at 10:30:09, plan frozen at 10:30:01 | 201, signal file missing | 422, no package written |
| Plan cites confirmation at 10:30:09, chart frozen at 10:30:01 | 201, signal included too early | 422, no package written |
| Both decisions exactly at 10:30:09, one cites the confirmation | Both exports returned 201. The snapshot-only ZIP omitted the signal. | Both returned 201 with matching PNG, chart metadata, manifest component hashes and confirmation JSON. |
| Retrospective capture without a frozen UTC instant, plan cutoff at 10:30:09 | 201 | 422, no package written |
| Plan cites correction observed at 10:31:09, attached chart frozen with original confirmation at 10:30:09 | 201 | 422, no package written |
| Both decisions at 10:31:09 with two revisions of one event | 201, only correction present | 201, both source-corrected and confirmed payloads present, with separate manifest paths |
| Chromium terminal replay, with and without saved PNG | The replay read 10:30 UTC. The evidence inspector, draft, POST and saved v1 all indicated 12:30 UTC. | The replay, inspector, planner, POST and saved v1 agree on 10:30 UTC. The operator's cutoff stays nine seconds before confirmation. |

Every rejection was checked for the change in SQLite package row count and the number of ZIPs and pending files. All three changes are zero on the corrected run. Each accepted export adds one row and one ZIP. The PNG was downloaded from the chart API in the Chromium flow and compared byte for byte with the posted canvas image. The exact selected candle, session ID, bookmark, displayed timestamps, chart metadata, submitted fields and persisted first version are in each receipt. The replay session ID remained `5b73abaf8fc8337930cceac2c0642c4449fa066ab5c48cd5de7bd9f7d42931d5`.

## Repetition

[The independent probe](probe.py) seeds the original event bytes into disposable SQLite storage, adds one controlled correction, and uses public endpoints for snapshots, plans, exports, downloads and replay. [The Chromium journey](terminal.cjs) resumes that recorded session in Market Terminal and submits real plans to the disposable API. Browser responses are not intercepted. The MetaTrader5 native module is disabled. This exercise verified the recorded fixture and did not connect to a broker or place orders.

Run the probe from the checkout being tested, with its Python and frontend dependencies and Playwright Chromium installed. Point `probe.py` and the output paths to the evidence directory when testing an older checkout. For example, from the corrected checkout:

```powershell
$evidence = "docs/midnight-saved-strategy/mt5-export-handoff/independent"
python "$evidence/probe.py" "$env:TEMP/independent-handoff.json" (git rev-parse HEAD) --browser
python "$evidence/verify.py"
```

[The comparison verifier](verify.py) checks the committed before/after receipts for rejection, boundary equality, distinct revisions, package writes and the two saved Chromium handoffs. Generated trade IDs, snapshot IDs and package hashes can vary on another run because exports include assembly times and the terminal renders the chart canvas. The original fixture, event key and replay session identity remain pinned.
