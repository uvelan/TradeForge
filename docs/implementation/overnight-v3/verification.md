# Overnight V3 verification

Run against base `e1ca9fa` in the isolated `codex/overnight-v3` checkout on 24 December 2026. This is local verification with controlled storage. The overnight worker was never enabled on the operator profile. No broker orders, real or simulated through a broker API, were sent.

## Test order and coverage

1. **Focused integration** passed 84 Python checks. These include existing comparison, rejected-watch and Live AI tests plus the overnight policy, model, discovery, books, reporting, export, supervisor, registry and end-to-end checks. The same set passed again after the supervisor correction. The generated Journal index passed its consistency check.
2. **End to end** used synthetic bid and ask prices, deterministic local reviewer replies and real paper desk, ledger, projection and export code. A and I each closed four fixture trades. J limited exposure to two. H and L made no admissions during cold start. The source desk had no new attempts or quantity, the six-book sentinel stayed intact and every V3 position settled before final reporting. Separate Chromium checks covered the six- and twelve-book panels at desktop and narrow widths and the implementation board.
3. **Frontend** passed the production TypeScript/Vite build, 118 Vitest cases and 6 Journal controls. The eight primary Playwright partitions passed 407 cases. Recording passed 27. Availability, receipt, playback, bookmarks, recorded clock and MT5 clock passed 62 in total. This makes **496 browser cases** with no skips in the matrix. Earlier targeted checks are excluded from this count.
4. **Restart and recovery** verified 39,692 ticks including 122 late records across process restart. Three additional Midnight fixture journeys passed. The built offline launcher reported zero live MT5 requests, failed responses, page exceptions or console errors and shut down normally. A disposable profile restored three backup files.
5. **Python regression** collected 4,328 unique identities. All six initial large partitions reached the enforced eight-minute cutoff under parallel load. The replacement invocations divided the same module assignments into 26 smaller groups. Each retained the project collection check, module membership and expected-skip rules. Checked the combined execution receipts as a multiset against the original collection. The partial timed-out attempts do not count toward the total.

## Supplementary checks

The standard matrix expects two local-archive skips and a third skip on Windows. For the two numerical cases, a separate run opened the pinned EURUSD and GBPUSD archive read-only and used disposable test storage. Both passed. The POSIX FIFO fixture passed under TradeForge WSL using temporary Linux dependencies. The three supplemental JUnit identities match the three skipped identities exactly.

The completed Python runs covered all **4,328 cases** including the disposable PostgreSQL recovery test and LEAN and NautilusTrader fixture checks. The longest completed matrix batch took 473.1 seconds. No invocation was allowed ten minutes. A Starlette deprecation warning about TestClient and httpx remains.

## Reproduction and limits

- Start with `python -m pytest -q research_backend/tests/test_overnight*.py` in a shell that expands wildcards. Include the existing comparison, rejected-watch and Live AI tests for focused compatibility. The browser smoke test is `frontend/e2e/overnight-v3.spec.ts`.
- The full matrix follows [checks.yml](../../../.github/workflows/checks.yml). Run on disposable profiles. Use the project-pinned optional engine runtimes and isolated PostgreSQL. Set `TRADEFORGE_T10_SOURCE_STORAGE` only for separate archive acceptance. Run the FIFO case on a POSIX filesystem.
- Local raw evidence under `.tradeforge-local/regression/` in the worktree includes the collected IDs, per-group JUnit and outcome files, browser reports, supplemental JUnit files and `verified.json`. These generated files stay out of version control.
- These results demonstrate behavior on fixtures, including cold-start and failure paths. They establish neither strategy returns nor overnight reliability with a live provider. The offline exports do not run external research engines. See [the operating guide](../../OVERNIGHT.md) before any paper activation.
