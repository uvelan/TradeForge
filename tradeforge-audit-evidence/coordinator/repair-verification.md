# Repair verification · 3 December 2026

The original findings describe the checkout before repairs. Findings below retain their original IDs so the reproductions, fixes and retests can be read together.

All ten findings passed their original audit cases on the repaired checkout. A second evaluator reproduced both P1 results independently. [Independent adjudication by finding](../evaluator/postfix.md)

| Finding | Change and reproduction |
|---|---|
| BE-F01 | OHLC expiry includes exactly the configured holding candles. The genuine EURUSD short expires at −0.72R. Its stop first trades one candle later. [OHLC receipt](../backend/backtest-fix-ohlc.json) |
| BE-F02 | Both engines check the second source candle for the first eligible breakout. The genuine OHLC case enters at 00:04 UTC and exits at +2R. The genuine tick case enters at 13:03:00.377 UTC and exits at −1.7016R. New saves identify engine version 2. [Boundary checks and saved-run compatibility](../backend/backtest-fix.md) |
| CHART-01 | The legend collapses. Overlapping marks can be inspected by layer, state, source candle, bounds and time of availability. The dense chart was checked at 1366×768 and 1440×900. [Dense chart](../chart-fixes/dense-1366x768.png) · [Overlay inspection](../chart-fixes/inspection-1440x900.png) |
| CHART-02 | Default session-strip hours agree with the session range indicators. An intentional override exposes the differing effective hours. [Override](../chart-fixes/session-override.png) |
| CHART-03 | The replay legend counts provisional SMT candidates before applying the confirmed-marker display filter. In the genuine paired replay, one candidate appeared at both 09:05 and 09:30 UTC, confirmed on the next candle in each case, and reappeared on rewind. [Independent browser receipt](../evaluator/postfix-smt.txt) |
| UI-F01 | Dock actions are inside the Layout menu. The native Chrome check measured pointer reachability at 100% and 125% zoom. [Full viewport at 125%](../fixes/ui/layout-native125-full.png) |
| UI-F02 | Workspace presets serialize density and supported panel preferences. Restore and reset apply the expected values on reload. Older presets can still be restored. [Independent browser checks](../evaluator/postfix.md) |
| UI-F03 | Four price plots and their axes are visible simultaneously with the inspector open. The price canvases measured 128 pixels tall at 1366×768 and 184 at 1440×900. [1366×768](../fixes/ui/four-panes-1366-zoom-1.png) · [Full viewport at 125%](../fixes/ui/four-panes-native125-full.png) · [Geometry](../fixes/ui/geometry.json) |
| UI-F04 | The strategy capability API exposes the supported fixed settings for each producer. The editor retains the JSON type when selecting a literal. A browser test corrects the old string `"2000"`, validates and saves the definition, reloads it and saves a second revision. [API checks](../backend/post-fix-catalog-tests.txt) · [Browser checks](post-fix-strategy-ai.log) |
| UI-F05 | The AI Review Center lists open plans without paper fills. Closing a selected plan in a second session rejects the stale export, clears the selection and disables Generate. Other trade views keep the full trade list. [Browser checks](post-fix-strategy-ai.log) |

### Regression checks

The three browser fixtures that failed in the audit were corrected in the repository. The MT5 stream fixture supplies the depth and quote fields consumed by the terminal. The recorded chart workspace explicitly selects the EURUSD request and completed 100 layout and navigation cycles. The oscillator test explicitly selects its two intended panes and verified the checkpoint across a server restart. Each oscillator phase deliberately skips the test for the other phase. [Recorded browser log](post-fix-recorded.log) · [Oscillator log](post-fix-oscillator.log)

Backend pytest collected 1,340 unique cases. The default inputs yielded 1,337 passes and three skips. Two of those skips passed with their pinned archive inputs. The remaining case uses a POSIX FIFO, unavailable in the Windows runtime. [Full backend results](../backend/post-fix-pytest.md)

The frontend production build and all 31 frontend unit tests passed. [Build log](post-fix-frontend-build.log) · [Unit log](post-fix-frontend-unit.log)

All 156 distinct cases in the default Playwright suite have a passing result. In the three isolated shards, 151 passed initially. For the five retests, the two compact-layout cases opened the collapsed chart legend, the single-layer market-structure chart regained its BOS and CHOCH captions, and the chart lifecycle and mobile viewport cases passed in isolation. The lifecycle test exercised all 100 navigation cycles. [Shard 1](post-fix-browser-shard-1.log) · [Shard 2](post-fix-browser-shard-2.log) · [Shard 3](post-fix-browser-shard-3.log) · [Archive, lifecycle and structure retests](post-fix-browser-retest-1.log) · [Drawing and mobile retests](post-fix-browser-retest-3.log)

The genuine paired-chart journey verified linked legends in both instrument orders and reopened the same confirmed SMT checkpoint after restart. The native Chrome zoom check measured 68 CSS pixels for each price plot at 1280×720 and 125% zoom. [Paired journey](../chart-fixes/paired-t10-verified/chart-journey.json) · [Restart receipt](../chart-fixes/paired-t10-verified/chart-reopened.json) · [Desktop and zoom checks](../fixes/ui/README.md)

All nine native drawing cases have passing results across the run and two isolated timeout retests. Live broker reliability and actual feed-arrival timing remain outside the evidence supplied by these local fixtures and archives. [Native suite](../fixes/ui/native-drawing.log) · [Pointer retest](../fixes/ui/native-drawing-retry.log) · [Lock retest](../fixes/ui/native-drawing-lock-retry.log)
