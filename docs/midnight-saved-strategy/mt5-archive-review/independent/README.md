# Independent review of saved MT5 replay and blind assessment

**Both independent checks passed on [66a82fc](https://github.com/uvelan/TradeForge/commit/66a82fc4d27ad818f25bd727ce9b5e00ed7ff745).** The receipt verifier confirmed the same replay session ID, native final candle and bookmark position on both versions.

The [reviewed receipt](before.json) was collected on [ffa403c](https://github.com/uvelan/TradeForge/commit/ffa403ce562f45ca4ae9bee6d8a9c908dd48f1b7). The [corrected receipt](after.json) repeats the same requests and Chromium journeys from a second clean, detached checkout. The broker was offline. These checks used the original recorded EURUSD/GBPUSD M1 fixture and disposable SQLite databases.

| Check | Reviewed commit | Corrected commit |
| --- | --- | --- |
| Saved MT5 bar replay, last candle, plan submitted without a chart | Replay, draft, submitted plan and saved v1 all said 12:30 UTC. Export returned 201 with a 12:30 UTC manifest. | Replay, draft, submitted plan, saved v1 and downloaded manifest all say 10:30 UTC. |
| Same terminal journey with a saved chart | The PNG reopened with cutoff 1796819400. Export returned 422 because its clock was unverified. | The saved and reopened chart retain the 12:30 native coordinate and record 10:30 UTC. Export returns 201 with matching chart bytes and manifest cutoff. |
| New blind review of the historically inconsistent capture | Export correctly returned 422. Opening the blind prompt returned 200 at 12:30 UTC, showing the confirmation and ten bars per lane. Assessment persisted one step. | Opening, attempting assessment with the *actual prior prompt hash*, and retrying all return a conflict. The assessment history stays empty. Chromium displays the diagnostic when opening this trade's practice page. |
| Existing assessment and valid decisions | The historical assessment was recorded before copying the database for comparison. | Its stored bytes and prompt hash survive restart. Valid snapshot-linked and signal-only decisions at 10:30:09 UTC each produce two ten-bar lanes and accept one assessment, with an idempotent retry. |

## Source and identity

The probe writes the ten original primary bars with TradeForge's production partition writer and derives `mt5-34f7bdfcb4b6` from the original feed identity, using the receipt's BID price basis. The final candle opened at 12:29 native and closed at 12:30 native, or 10:30 UTC. The signal receipt was observed nine seconds later. [Preparation receipt](prepared.json) · [Original recorded fixture](../../mt5-time-review/independent/tradeforge-independent-legacy-61.json)

The committed [previous upgrade probe](../../mt5-decision-trust/independent/probe.py) created the inconsistent snapshot, original linked plan and issued package on 28ac322. Preparation on ffa403c assessed a separate historical plan and kept the original plan open. Each comparison run started from a copy of this prepared storage. The three replies under `blind` in each receipt include the opening response, assessment and retry, with per-call review-step counts. The recorded SHA-256 values cover the historical PNG, raw metadata, existing ZIP and previously assessed step payload.

## Repeat the checks

Use the TradeForge Python environment, frontend dependencies and Playwright Chromium. Run [probe.py](probe.py) from outside each clean checkout. First run the previous upgrade probe against 28ac322 to create the empty-to-populated storage and seed receipt. Prepare a second historical plan and the saved partition with `probe.py REVIEWED STORAGE SEED_JSON prepared.json --prepare`, then copy that storage into separate disposable directories. Run these from the evidence directory:

```text
python probe.py REVIEWED RED_STORAGE SEED_JSON before.json --prepared prepared.json
python probe.py CORRECTED GREEN_STORAGE SEED_JSON after.json --prepared prepared.json --before before.json
python verify.py
```

[The Chromium script](terminal.cjs) opens Market Terminal, selects saved MT5 M1 through the workspace preferences, starts Bar replay, seeks the final candle, saves a bookmark and submits the two plans. It requests export through the public API. The probe downloads the resulting ZIPs, records every member hash, and checks the old package identity again. [The receipt verifier](verify.py) checks the before/after results without a running server.
