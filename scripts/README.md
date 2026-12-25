# Scripts Organization (`W4-B`)

Scripts are grouped into five packages with BOM-free compatibility shims retained at every original `scripts/<name>.py` path so existing CLI commands, CI workflows, PowerShell wrappers, and imports remain unchanged:

| Package | Count | Contents |
|---|---:|---|
| `scripts/launchers/` | 5 | `terminal`, `supervisor`, `service_health`, `market_preview`, `delivery` |
| `scripts/ops/` | 8 | `postgres_*`, `forex_backup`, `restore_local_workspace`, `public_catalog`, `public_market_history` |
| `scripts/ai/` | 40 | `ai_*.py` training, comparison, replay, and evaluation utilities |
| `scripts/midnight/` | 46 | `midnight_*.py` study, calendar, audit, and monitoring utilities |
| `scripts/verify/` | 46 | `verify_*.py` verification runners and harnesses (`verify_changes`, `verify_postgres_migration`, `verify_t10_*`, etc.) |

Canonical entry points preserved at top level (directly or via shim):
- `python -m scripts.terminal` (`scripts/launchers/terminal.py`)
- `python -m scripts.build_method_index` (`scripts/build_method_index.py`)
- `python -m scripts.verify_postgres_migration` (`scripts/verify/verify_postgres_migration.py`)
- `python scripts/verify_changes.py` (`scripts/verify/verify_changes.py`)

Note: `scripts/verify/verify_changes.py` parses `requirements.lock` comments (including inline `#`), `--hash=` flags (any whitespace), continuations, and PEP 508 environment markers (via `packaging.markers.Marker`), and fails closed on malformed lines.
