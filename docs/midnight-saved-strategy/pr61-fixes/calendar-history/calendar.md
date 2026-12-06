# Saved calendar replay

Both sessions were captured through real HTTP servers with disposable databases. The quote manifest, rule hash, calendar hash, case ID, cutoff, full response SHA-256, candle digest, gate digest and run ID are recorded in the receipts. Account, journal, paper, operator and strategy-run counts were checked before and after the read-only probes.

| Input and decision | Reviewed 5d71dcd | Corrected 51ae9ba |
|---|---|---|
| Generated qualification quotes, GBP/USD short `46784a119dd5b99fd057` at 1780899120 | 200 before noise; adding `00-unrelated.json` with unsupported schema caused a 409. [HTTP responses](calendar-fixture-before.json) | Before and after restart, the direct decision and the saved Trade Plan link returned exactly the original response bytes. Replacing or removing A returned 409 with its required digest. [HTTP responses](calendar-fixture-after.json) |
| Historical MetaQuotes-Demo GBP/USD short `9943bf8fd1e2e68f4cf1` at 1780900560 | 200 before noise and 409 after the same addition. [HTTP responses](calendar-historical-before.json) | The restarted replay returned exactly the original bytes and reproduced the 18-point reward, 44-point risk rejection. The plan endpoint returned 409. [HTTP responses](calendar-historical-after.json) |

Both corrected runs used archived calendar A, SHA-256 `b5a9de3d968ab4abfb29b476c06e86000b8b5ac522cf5ece62b5662143c5af56`. A was renamed to `retained-A.json`, a valid B became the default, and unsupported-schema and malformed JSON files sorted before either. Explicit absent-calendar controls kept their original run identity and null calendar digest across restart. Removing A did not switch either archived result to B.

The saved-strategy resolver hashes the bytes of archive candidates and validates the matching byte buffer. It then reconstructs and checks the complete saved pin. A new default still passes the normal calendar validator. Legacy ID-only replay still computes registered input identities and ignores nonmatching invalid archive entries while searching. Legacy v1 keeps its original unpinned behavior.

## Reproduce

Run these commands from the corrected checkout. For the before probes point `--repo` to a separate checkout of `5d71dcd9c6bb19c04e53e7f89549a05e4126ddbd`. For the after probes use `51ae9ba5cb1b927601dd3c2d01dc66a08041f482`. The driver starts, stops and restarts isolated loopback APIs. Only the historical probe requires the owner's raw quote archive.

```powershell
python -m scripts.verify_midnight_calendar_noise --repo $reviewed --dataset fixture --expect before --out fixture-before.json
python -m scripts.verify_midnight_calendar_noise --repo $reviewed --dataset historical --quotes K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1 --expect before --out historical-before.json
python -m scripts.verify_midnight_calendar_noise --repo $corrected --dataset fixture --expect after --out fixture-after.json
python -m scripts.verify_midnight_calendar_noise --repo $corrected --dataset historical --quotes K:/Projects/TradeForge/storage/midnight-fvg-quotes-v1 --expect after --out historical-after.json
python -m pytest -q research_backend/tests/test_midnight_pinned_sources.py research_backend/tests/test_midnight_calendar_archive.py
```
