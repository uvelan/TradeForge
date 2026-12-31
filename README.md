# TradeForge

[Cash lab and independent research checks](docs/research/CASH_LAB.md) · Broker replay, public NSE sample, FX reconciliation and local MCP.

Planning · [Continuous Forex and Indian markets roadmap](docs/MULTI_MARKET_IMPLEMENTATION_PLAN.md) · [Learning Journal and chart demonstrations](docs/LEARNING_JOURNAL_IMPLEMENTATION.md) · [Implementation backlog](docs/MULTI_MARKET_BACKLOG.csv)

Run `.\start-progress.ps1` in PowerShell, then open the local [delivery dashboard](http://127.0.0.1:18765/). The [delivery guide](docs/progress/README.md) covers task checkpoints, recovery and local AI setup.

Under **Forex → Strategy Lab → Three-Candle CRT**, compare the [Phase 1 level retest](docs/research/hw-strategies/three-candle-backtest.md), [Phase 2 zone entries](docs/research/hw-strategies/phase2-backtest.md) and [Phase 3 SMT and multi-timeframe entries](docs/research/hw-strategies/phase3-backtest.md). Choose **Sessions** or **All phases** for [session sweeps, range entries, chart review and the combined backtest](docs/research/hw-strategies/all-phases.md). Replay uses local GBPUSD and AUDUSD quote archives.

[Connected markets guide](docs/CONNECTED_MARKETS.md) · Cash strategy versions, provider data, paper execution, walk-forward research and local coaching. Kite is read-only. Legacy live order switches have no effect.

[Provider priorities and data checks](docs/market-data-priority.md) covers automatic failover, quote freshness, and backtest coverage.

Use the header to switch between **Forex** and **India**. Forex opens the terminal and research suite, with practice feeds under **Market Terminal → Connected markets**. India opens directly to the NSE and BSE desk, with cash strategies and paper accounts under **Portfolio**. In India → Settings, connect [Zerodha Kite](docs/CONNECTED_MARKETS.md#connect-kite-from-india-settings) or [Upstox](docs/CONNECTED_MARKETS.md#connect-upstox-from-india-settings) and check both exchanges. See the [feature inventory and gaps](docs/MARKET_WORKSPACES.md). The [operator guide](docs/CONNECTED_MARKETS.md) covers data sources, permissions, model assumptions and rollback.

TradeForge supports local research. The main dashboard includes chart replay, trade planning, illustrative risk estimates, manual AI review packages, a learning journal, and local Dukascopy BI5 import. The Data Library links to the fixed-point catalog for persisted synthetic EURUSD candles and bounded MT5 date-range imports.

## Start on Linux

Use 64-bit Python 3.13 and Node 24 in a clean checkout. The single-process launcher uses loopback and disables MT5. Choose an empty practice profile for a first install.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
export TRADEFORGE_STORAGE="$HOME/.local/share/tradeforge-practice"
python -m scripts.terminal install
python -m scripts.terminal start
```

Open <http://127.0.0.1:4180>. In Data Library, **Download historical Dukascopy ticks** contacts the archive only on submission. The [Forex guide](docs/FOREX_RELEASE.md) covers saved strategies, practice, forward review and Linux checks.

## Start on Windows

From the repository root, using 64-bit Python 3.13 and Node 24:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
npm --prefix frontend ci
.\start-api.ps1
```

In another PowerShell window run `.\start-terminal.ps1`. Open <http://127.0.0.1:4180> for the research dashboard. To generate and persist a fixture, select **Data Library → Open fixed-point catalog → Generate EURUSD simulation**. Data lives under `storage` by default, with research data under `storage/research`. Set `TRADEFORGE_STORAGE` before starting the API to change that base. `TRADEFORGE_MT5_TERMINAL` selects an installed terminal for the fixed-point catalog.

Open **Data Library → Live quote recorder** to sample MT5 bid and ask prices or select **Tick history** for overlapping reads and recovery on a supported feed. Choose the exact broker symbols, interval and duration, then select **Start recording**. The API continues recording when you navigate away. Stop and download a JSONL file from recording history. For a finished tick session, choose **Preview candles** to inspect M1 or M5 bid and ask prices, late ticks and missing intervals. See [recording limits, clock quality and verification](docs/LIVE_QUOTE_RECORDING.md).

Open **Market Terminal → Recordings** to monitor live tick sessions, replay synchronized symbols, inspect gaps and M1–H4 candles, and manage opt-in scheduling and historical archives. See the [Market Data Engine guide](docs/MARKET_DATA_ENGINE.md). Choose **Signal monitor** to [configure closed-bar alerts, scan recordings and replay a saved alert](docs/RECORDING_SIGNAL_MONITOR.md).

The MT5 status probe uses the current terminal configuration. Synthetic candles are fixed fixtures and independently generated for each timeframe. Use them to exercise the application workflow.

Select **Binance Spot** in the Market Terminal to chart BTC/USDT. The app requests completed history through the public REST API and subscribes to live chart updates in the browser. The source label reports the connection state. This feed is for chart viewing and requires no API key.

To import broker history, select M1, M5, M15, or M30, enter the exact symbol shown in MT5, choose a UTC date range with an exclusive end, and select **Import MT5 candles**. M1 accepts up to six full UTC days per request. A coverage notice appears when the broker returns fewer candles than the requested interval contains.

Open **Market Terminal → Paper trading → Forward testing** for [paper execution against recorded ticks](docs/FORWARD_TESTING.md). Open **Market Terminal → Recordings → Operations** for [feed health, optional recovery, scheduled paper accounts and verified backups](docs/OPERATIONS.md).

Open **Market Terminal → Paper trading → Forward review** to [compare reconciled sessions, inspect fills and save lessons](docs/FORWARD_REVIEW.md).

Open **Learning Journal → Open coach** or **Market Terminal → Paper trading → Broker simulation** for [offline practice and the combined verification guide](docs/PRACTICE_BUNDLE.md).

See the [offline Forex guide](docs/FOREX_RELEASE.md) for draft assessment, recorded chart practice, exact-bar comparisons, batch research, paper exit studies and the optional single-process launcher.

## Verify

Use a clean worktree with its own frontend dependencies. The runtime environment above omits pytest. Create a separate public [verification environment](docs/implementation/environment/README.md) for the checks below. Stop on any failed step.

```powershell
$root = Join-Path $env:TEMP ('tf-verify-' + [guid]::NewGuid().ToString('N'))
python -m venv "$root/venv"
$python = "$root/venv/Scripts/python.exe"
& $python -m scripts.dependency_profiles --public --verification --out "$root/public.lock"
& $python -m pip install --require-hashes -r "$root/public.lock"
& $python -m pip check
$env:TRADEFORGE_STORAGE = "$root/profile"
$env:TRADEFORGE_DATA_DIR = "$root/profile/research"
$env:TRADEFORGE_E2E_PYTHON = $python
npm --prefix frontend ci
& $python -m pytest -q
npm --prefix frontend run build
npm --prefix frontend test
Set-Location frontend
node node_modules/@playwright/test/cli.js install chromium
npm run e2e
```

For the complete public Windows cycle run `& $python scripts/verify_changes.py --windows-public` from the repository root. See [local verification](docs/LOCAL_VERIFICATION.md) for targeted checks and full private-archive prerequisites. The browser suite starts isolated servers. Free ports 8000 and 4180 before running it. See the [credential migration guide](docs/CREDENTIAL_MIGRATION.md) for scoped secrets (`TRADEFORGE_OPENAI_API_KEY` exclusively) and hardened DPAPI vaults, and the [implementation status](docs/IMPLEMENTATION_STATUS.md) for coverage and outstanding work.
