# EURUSD forward test

Open **Forex → Strategy Lab → Three-Candle CRT → EURUSD forward** in the connected app. Choose **Start paper test** if no test is active. Starting records the server time and freezes the rules for both feeds. This is a prospective, post-close simulation. It sends no broker orders, requests no account credentials and does not control the separate trading or automation systems.

## Frozen rules

The EURUSD setting was selected in the five-year comparison ending 17 December 2026. It had only 19 MetaQuotes and 14 Exness closes. Keep that historical sample separate from the new observations.

- Use EURUSD and same-feed GBPUSD, the prior completed FX day's liquidity, the H4 reclaim and the H1 sweep. Require the daily sweep.
- Use the 17:00–07:00 New York range for SMT. Start the first eligible H1 sweep at 07:00 New York. Freeze the first qualifying setup. The earliest decision follows the 08:00 close.
- Use the intrabar break and retest of the broken level only. The first eligible fill must be strictly later than the arming millisecond. No FVG retest. Entry expires at 11:00.
- Stop one point beyond the H1 extreme, target 2R before costs, time exit from 16:55. Buy at the ask and sell at the bid, using the shared [New York replay rules](ny-reversal.md) for resting limits, stops and exits.
- Recorded spreads are reflected in executable prices. Deduct an additional five points (0.5 pip) once per closed round trip. Actual fees and slippage may differ from this allowance. One R is the original entry-to-stop distance. No financing or additional commission is modeled.

## Timing and operation

Only full weekday FX sessions opening strictly after registration qualify. The 17:00 New York rollover sets the next FX day. A previous weekday of quotes supplies context only. At 17:10 New York or later, independent workers check each unprocessed day in order. The backend must be running to collect quotes. The panel can be closed. On restart, the connected backend catches up from the first pending day. No system scheduled task is installed.

- **MetaQuotes Demo** reads bounded EURUSD and GBPUSD history through the local MT5 connection. Use a terminal connected to MetaQuotes-Demo with five-digit prices. The app checks the server before and after reads. Another server cannot substitute for it.
- **Exness Standard** reads the public monthly tick archives and checks the symbols, prices and timestamps. Publication can lag the FX close. No Exness login is required.
- A failed capture stays pending with a reason and a 30-minute retry interval. The other feed can advance. The offline launcher pauses both captures. The panel refreshes about once a minute during an active run. **Refresh latest** reloads the saved results.
- A gap over five minutes truncates a stream, with up to 15 minutes allowed at daily open. An incomplete prior weekday can prevent the daily check. **Show all windows** exposes missing context, gaps and no-trade outcomes. An unresolved fill is counted separately and contributes no realized return. The two feeds can reflect the same market events. Do not sum their returns or trade counts into one account.
- **Stop paper test** ends the registration permanently, including pending captures. A new registration starts a separate sample. Select an earlier registration to inspect its results, or **Download forward evidence** to export its rules, per-feed summaries, decisions, quote counts and input digests.

The local archive is under `TRADEFORGE_DATA_DIR/crt-ny-forward` (default `storage/research/crt-ny-forward`). Back it up separately with the source history. Each feed has a chain of checksummed daily receipts. The registration records the engine and source code digest. A change to pinned code pauses scoring. Restart the updated backend, stop the previous registration and create a new one to test changed rules. Receipts preserve simulation evidence. They cannot establish broker fills or tick arrival times.
