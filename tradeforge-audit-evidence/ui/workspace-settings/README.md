# Workspace settings runtime reconciliation

The remaining 34 workspace setting cases ran in the normal application. Chromium 159.0.815.4.6 used a fresh browser profile on loopback. The pane and panel run used synthetic DEMO data solely to test the interface. The session run used genuine pinned EURUSD M5 BID candles from Dukascopy, 2025-11-13 13:00–14:00 UTC, imported into a temporary store. It used replay cutoff 13:50 UTC and tested all three market timezones against the same four completed candles. Product files and user stores were untouched.

Each case in [inventory-updates.csv](inventory-updates.csv) is **runtime exercised / pass** for the stated action and consumer. No remaining source-only setting in the assigned `SET-05`, `SET-06`, `SET-10`, `SET-11`, `SET-15`, `UI-01` and `UI-02` groups. Individual measurements are keyed by exact inventory ID. [Workspace log](workspace.json) · [Session log](sessions.json) · [DEMO workspace reproducer](workspace.mjs) · [Archived session reproducer](sessions.mjs)

| IDs | Observed consuming effect |
|---|---|
| UI-01.page; UI-02.terminal-tab | Strategy Lab and Watchlist tab returned after browser reload; the correct section heading and selected tab were present. |
| SET-05.preset-new-name | Duplicate name rejected, cancelled rename retained the original, and successful new name remained after reload. |
| SET-06 panel-watchlist, panel-toolbar, panel-inspector, panel-tools | Each Show toggle removed its actual owning panel, remained collapsed after reload, and restored on check. |
| SET-06 panel-watchlist-size, panel-toolbar-size, panel-inspector-size, panel-tools-size | Actual watchlist width changed 318→218px, toolbar height 42→112px, inspector width 218→278px and rail width 48→68px; measurements remained after reload. The watchlist and inspector content widths exclude their 2px borders. |
| SET-10 view 2–4 instrument and timeframe | Six UI changes produced corresponding live normal-app requests, HTTP 200, and reloaded rendered pane canvases. Final panes used GBPUSD M15, USDJPY M30 and XAUUSD H1. |
| SET-11 link-instrument; link-timeframe | Both toggles hid the independent peer selector and applied the primary choice to view 2. Disabling restored standalone GBPUSD or M15. State survived reload. |
| SET-11 link-crosshair; link-range; link-zoom | Crosshair produced two actual peer updates. Range-only moved peer center while keeping its 47.5-bar span. Zoom-only changed peer span from 47.5 to about 43.09 bars while preserving center. Each mode was independently toggled and survived reload. |
| SET-11 link-replay | Same two-pane quick replay request had no secondary view when Off, and included GBPUSD M30 view 2 when On. Both choice states survived reload and the normal app opened each requested replay. |
| SET-15 session-v1-london; session-v1-new-york | Malformed hours visibly rejected; chosen local windows both mapped to 18:30–18:50 IST and consumed four completed bars. Values persisted. Asia hours were also repeated as a control. |
| SET-15 kill-v1-asia/london/new-york; overlay-v1-asia/london/new-york | Each overlay checkbox changed real chart-canvas pixels at identical replay cutoff. Moving the eligible local window by five minutes changed canvas pixels again for each session, and values persisted. Pixel hashes demonstrate changed rendering with these inputs. They do not independently validate the full session calendar and geometry. |
| SET-15 levels-v1-asia/london/new-york | Each enabled output exposed completed high 1.16249 Active and low 1.16166 Pierced without reclaim, with anchors and first-known time where applicable. Values persisted. |

The comprehensive checked outcomes apply to alternate values at these inputs. Full allowed-domain sampling, other data providers, and unusual DST transitions were outside this targeted retest. [Workspace screenshot](pane-settings.png) · [Session screenshot](session-settings-1366.png) · [Existing linked-workspace regression](../../coordinator/browser-default.log#L46) · [Panel and named layout regression](../../coordinator/browser-default.log#L115)
