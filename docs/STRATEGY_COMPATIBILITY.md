# Strategy compatibility

Open **Learning Journal → Browse methods → Strategy compatibility**. Search by strategy name, reference, version, venue, symbol, peer, timeframe or supported workflow. Expand a row for the decision rules, dependencies, limits, hashes and related lesson. Saved names are local display labels. If a name resembles a credential, URL or path, use the source identifier to distinguish the version.

The report answers which evaluation paths understand a definition. It never starts a worker, opens a broker connection, reads a quote archive, changes an account or enables orders. An empty symbol list means that an instrument must be supplied by the calling workflow. A supporting lesson can describe a related concept without certifying the strategy.

## States

| State | Meaning |
| --- | --- |
| Paper eligible | A built-in signal has a native adapter in the shared paper simulator. A separately configured session must still pass every market, cost, sizing and risk check. |
| Research only | A research, alert, replay or legacy simulation workflow exists. Its operating conditions still apply. The shared paper session cannot dispatch it. |
| Suspended | The definition or required implementation cannot be verified, the rule is incomplete, or this configuration has no admissible workflow. |
| Retired | An archived Strategy Builder family retains its history. The evaluator excludes all its versions. |

No row grants real execution authority. A published capability describes an implementation. It gives no assurance of data availability, validation parity, performance or profit. Replay qualification, shadow promotion and live permission require separate evidence.

## Coverage and examples

* The shared paper session exposes four FX gap-formation templates for EURUSD, GBPUSD, AUDUSD and NZDUSD. It also exposes a bid-close trend template for each of NSE and BSE. Cash templates leave the listing unbound until session creation. These six rows represent policy choices. A session can select at most four lanes. An eligible template still needs a dated registry, an active book, closed contiguous bars, approved costs and sufficient paper capital.
* The FX inventory includes Strategy Builder drafts, the recording example, the Forex Lab definitions, prior-range breakout, the three-candle CRT studies, Midnight variants, recorder watches and reusable confirmations. A condition such as SMT needs a matched peer and a separate trade definition. It cannot independently issue an order. Template aliases sharing the same underlying rule can share a configuration fingerprint.
* Saved schema 1 graphs require revision. Schema 2 graphs are revalidated against the current producer contracts and their saved semantic fingerprints. A matching frozen series can support archive evaluation. Verified Dukascopy imports can support a historical single attempt. The MT5 recording adapter separately checks BID basis, zero modeled delay and aggregation requirements. The legacy portfolio additionally requires compatible risk and price increments, default weekly hours and zero embedded costs. For example, a modeled commission can leave recording automation available while excluding portfolio simulation.
* Midnight schema 3 includes strict, baseline, sequential, external and context definitions. The report checks saved timeframe, variant, rule, rollover and semantic pins without opening any operator manifest or calendar. The native evaluator checks actual source bytes and dates. Normalized, reference and adaptive studies have dedicated research paths outside schema 3. No historical result qualifies the live monitor.
* Indian cash versions retain opening range, VWAP or trend settings, gate intervals, peer symbols, fees and manual or forward-only constraints. A five-bar trend window compares identical averages and cannot produce a strict difference. Depth and latency require recorded observations. Trade-volume rules cannot use a count of book updates as traded volume.
* Daily SMA and breakout rules cover FX and Indian listings. Each saved rule revision uses its own periods and costs. A daily close informs a subsequent open. An unresolved holding across sessions still needs an independent holdings and reconciliation workflow.

## Evidence and API

`GET /api/markets/strategies/compatibility` is read-only. Use `market=ALL|FX|INDIA`, `origin=ALL|SAVED|BUILTIN`, `state=ALL|RESEARCH_ONLY|PAPER_ELIGIBLE|SUSPENDED|RETIRED`, `q`, `offset` and `limit`. The default page has 50 rows and the maximum is 100. For example, `?market=INDIA&origin=SAVED&limit=20` lists the first 20 matching saved versions. The response has filtered `total`, global `counts`, `items`, and `order_authority=false`. Each request takes its own database snapshot. Restart paging after an edit.

The three saved inventories are `strategy_versions`, `cash_rule` and `daily_research` restricted to `kind='RULE'`. These include historical revisions. Session receipts, trade plans, individual chart drawings, arbitrary scripts and journal notes do not register additional strategy versions. A built-in family has one contract per implementation or exposed variant. Individual parameter combinations stay within that contract.

| Field | Evidence |
| --- | --- |
| `source_ref` and `id` | The original version ID or a built-in key, and the report's deterministic identity. Unexpected identifiers are hashed. |
| `definition_digest` | SHA-256 of canonical saved contents or the packaged template specification. Unreadable evidence is fingerprinted in its raw form. |
| `configuration_digest` | The verified FX semantic fingerprint, the normalized cash or daily rules hash, or the definition digest for a built-in specification without a separate configuration. An invalid record uses its evidence digest and is suspended. |
| `code_digest` | Current implementation group hash over the named local files in `strategy_compat.ENGINES`, with line endings normalized. Missing files suspend the corresponding implementation. This records the inspected release and does not reconstruct code used during past runs. |
| `contract_digest` | SHA-256 of all displayed contract fields, including state, capabilities and reasons, before adding this final digest. |

A match between two digests establishes equality of the hashed inputs only. Existing immutable ledgers remain authoritative for the data, execution configuration and outcomes of individual runs. The report persists no new approvals. Disabling its route and UI leaves every saved strategy unchanged.
