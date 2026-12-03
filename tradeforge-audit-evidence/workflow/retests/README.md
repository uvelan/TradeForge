# Diagnostic browser retests

The runner copied the current frontend to a temporary directory, with a junction to the installed dependencies and read-only access to the checked-in historical inputs. It used disposable backend stores, separate loopback ports and Playwright browser contexts. The checked-in tests, runner and product files retained their original contents. The patches record the complete changes to the temporary specs.

| Case | Stock result | Diagnostic change and result | Disposition |
|---|---|---|---|
| MT5 stream | 1 failed in the default suite. The Watchlist selector timed out before the stream assertions. [Stock run](../../coordinator/browser-default.log) | Filled the required /market/mt5/depth payload with source, symbol, supported, digits, timestamp and bid/ask rows. Added the required as_of to the quote mock. The Watchlist became visible without extra interaction. All stock same-bar, new-bar, quote, fallback, late-event and source-switch assertions ran. Exit 0, 1 passed, 0 failed, 0 skipped. [Patch](mt5.patch) · [Log](mt5.log) | Fixture drift. The broad route mock returned an array for depth, while the current depth panel reads bids, asks and as_of. Broker availability remains unverified by this controlled EventSource. |
| Genuine dual-chart oscillators | 1 failed, 1 skipped. GBPUSD appeared in the numbered pane and the default SMT comparison lane, so the request had one extra view. The stock wrapper stopped before restart. [Stock run](../../chart/t10-numerical.log) | Selected SMT comparison none before Bar replay, retaining the separate numbered GBPUSD pane. All original series, cutoff, persistence, rewind and restart assertions ran. Exit 0 in both API/browser processes, 2 distinct tests passed, 0 failed, and 2 phase-specific skips in aggregate. [Patch](indicators.patch) · [Log](indicators.log) · [Chart receipt](dual-chart-indicators-checkpoint.json) | Test configuration drift. The paired oscillator journey works for its intended layout once the additional, valid SMT view is explicitly disabled. |

The first diagnostic oscillator launch used a nested temp data directory and the comparison fixture rejected it before tests ran. The successful run used the required direct temp directory named tradeforge-e2e-*. [Initial launch log](indicators-launch-first.log)

Run from the project root using the following commands. The diagnostic runner writes its patches and the oscillator receipt in this directory.

~~~powershell
.\.venv\Scripts\python.exe tradeforge-audit-evidence/workflow/retests/retest.py mt5
.\.venv\Scripts\python.exe tradeforge-audit-evidence/workflow/retests/retest.py indicators
~~~
