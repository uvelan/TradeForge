# Credential Migration Guide

TradeForge uses dedicated, scoped environment variables and OS-backed credential stores so no secrets enter Git, CI logs, or frontend bundles.

## AI API Key (`TRADEFORGE_OPENAI_API_KEY`)

Starting in Wave 2 (`W2-D`), the optional AI feature requires **`TRADEFORGE_OPENAI_API_KEY`** exclusively and no longer falls back to generic or unprefixed `OPENAI_API_KEY`.

- **Local setup (Windows PowerShell):**
  ```powershell
  $env:TRADEFORGE_OPENAI_API_KEY = "<your-key>"
  ```
- **Local setup (Linux/macOS):**
  ```bash
  export TRADEFORGE_OPENAI_API_KEY="<your-key>"
  ```
- **CI:** Never configure a real API key in GitHub Actions workflows. Tests exercise missing-key and dummy-key paths offline.

## Broker / Market Vaults

- Windows DPAPI vaults (`kite_store.py`, `postgres.py`) validate regular-file type, link count (`nlink == 1`), file identity, and byte limits before reading, write atomically with sync, and zero decrypted native buffers before freeing.
- Rotate any credential that was previously passed via an unscoped variable or stored outside the encrypted vault.

## Browser Verification Helpers

Run from the repository root with Playwright Chromium installed and `TRADEFORGE_TEST_PYTHON` pointing to the project venv:

- `npm --prefix frontend run test:health` — loopback service-health dashboard desktop/mobile verification (`frontend/scripts/test-health.cjs`).
- `npm --prefix frontend run test:venue-clock` — offline venue session transition verification (`frontend/scripts/test-venue-clock.cjs`).
