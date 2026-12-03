# Post-fix backend verification

The default backend suite accounted for 1,340 unique test IDs. Results were 1,337 passed, three skipped, zero failed and zero errors. Both skipped historical prefix cases passed when rerun with the read-only archive input. Windows lacks os.mkfifo for the remaining POSIX test. All runs exited 0. [Per-test aggregate](post-fix-pytest-combined.json) · [Final ordered collection](post-fix-final-collected.txt) · [Aggregate verifier](summarize_post_fix_pytest.py)

The four main runs used the initial collection of 1,338 IDs. The shard runner collected the full default backend suite, compared the complete ordered list, then selected an exact range. The final collection differed by two catalog cases. Those cases passed after the change landed, and the updated catalog also passed a 110-case compatibility run across definitions, the evaluator and strategy integrity. Those 110 results overlap the main verification and are counted once. Pytest automatically assigned each process a disposable archive and research database. [Frozen collection](post-fix-pytest-collected.txt) · [Shard runner](post_fix_pytest.py) · [Isolation hook](../../conftest.py)

| Check | Command | Outcome |
|---|---|---|
| Shard 1 | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.post_fix_pytest 0 300 | 299 passed, one POSIX FIFO skip. [Log](post-fix-pytest-0-300.txt) |
| Shard 2 | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.post_fix_pytest 300 650 | 350 passed. [Log](post-fix-pytest-300-650.txt) |
| Shard 3 | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.post_fix_pytest 650 1000 | 350 passed. [Log](post-fix-pytest-650-1000.txt) |
| Shard 4 | .\.venv\Scripts\python.exe -B -m tradeforge-audit-evidence.backend.post_fix_pytest 1000 1338 | 336 passed, two archive opt-in skips. [Log](post-fix-pytest-1000-1338.txt) |
| Late catalog cases | Keyword test_catalog_exposes_only_supported_strategy_literals in research_backend/tests/test_strategy_definitions.py | Two passed. [Log](post-fix-catalog-tests.txt) |
| Updated catalog compatibility | .\.venv\Scripts\python.exe -B -m pytest -q -ra -p no:cacheprovider research_backend/tests/test_strategy_definitions.py research_backend/tests/test_strategy_evaluator.py research_backend/tests/test_strategy_integrity.py | 110 passed. [Log](post-fix-catalog-compatibility.txt) |
| Pinned historical cases | Set TRADEFORGE_T10_SOURCE_STORAGE to the absolute storage directory. Run .\.venv\Scripts\python.exe -B -m pytest -q -ra -p no:cacheprovider research_backend/tests/test_t10_numerical_acceptance.py | Both historical cases passed. [Log](post-fix-pytest-pinned.txt) |

