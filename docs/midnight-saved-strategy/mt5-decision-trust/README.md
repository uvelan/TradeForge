# Snapshot clock and paper decision boundaries

Reviewed commit [28ac322](https://github.com/uvelan/TradeForge/commit/28ac322c2c705690700a2b1f2228a5c16db9db1f). Implementation [7aa4b65](https://github.com/uvelan/TradeForge/commit/7aa4b65e2e198a5adc476c6873b8b5b047430591).

| Defect | Corrected behavior |
| --- | --- |
| Native broker close submitted as UTC | Snapshot creation verifies the native coordinate against the original signal capture or an immutable replay session and its recorded feed. Winter 12:30 native projects to 10:30Z. The linked confirmation remains unavailable until 10:30:09Z. The inconsistent pair returns 409. Export revalidates stored pairs before publishing any package. |
| Later chart admitted into an earlier paper plan | Initial entry applies the same earliest evidence boundary as export before selecting a quote. The 10:29:59Z plan cannot cite the chart frozen at 10:30:09Z and returns 409 without a fill, including on retry. Equality exports and fills 1,000 EUR at the first later quote with an idempotent fill identity. |

The public snapshot contract adds optional clock_replay_session_id for an unlinked MT5 replay. The terminal submits this alongside chart_cutoff_native. The server recomputes the UTC projection from stored native bars and the documented feed clock. A replay reference without the corresponding native coordinate cannot authorize a frozen snapshot. Unknown or ambiguous broker clocks fail verification. Standalone UTC observation receipts retain their existing signal knowledge checks, including equality at 10:30:09Z.

Legacy PNGs, metadata and existing packages remain readable and immutable. A legacy native snapshot without enough provenance cannot authorize a new export. Existing paper position retries and management preserve their original ledger and plan version.

## Verification

The [independent review](independent/README.md) includes public request/response pairs, actual baseline ZIP manifest and confirmation JSON, database and file write counts, plan identities, filled quantities and checksums. Its baseline and corrected runs use clean detached checkouts and disposable storage. Its upgrade check reuses the original disposable database to verify old snapshots, packages and paper positions.

The focused command passed 60 tests across test_decision_trust, test_frozen_plan_exports, test_mt5_recorded_cutoff, test_plan_paper, test_mt5_time_domains, test_midnight_calendar_wiring, test_midnight_calendar_archive, test_midnight_run_history and test_midnight_strategy_plan. The original 54 tests stayed green. All eight recorded-clock Chromium journeys passed against a local API, including ordinary winter/summer replay, undocumented clock diagnostics, saved recorded replay, UTC archive, and plan submission with and without a snapshot. TypeScript, production build and all 53 frontend unit tests passed.

All MT5 results here use the original recorded December 9 EURUSD/GBPUSD M1 fixture or controlled seasonal variants. Paper results use the normal importer with the controlled BI5 ticks. No connected terminal or broker order was involved. The PR description links both hosted workflows for the final pushed head.
