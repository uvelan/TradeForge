# Architecture

TradeForge runs as a single-user, loopback-only local application with research and paper-trading workflows only (real-money broker routing is disabled).

## Runtime components

- **API server ([`tradeforge/api.py`](../tradeforge/api.py)):** One FastAPI application owns the fixed-point catalog, mounts the research API (`research_backend/app`), and serializes local MT5 access per instance. `TrustedHostMiddleware` restricts hosts to `localhost` / `127.0.0.1`, and `OriginPolicyMiddleware` rejects duplicate, malformed, or untrusted `Origin` headers across all HTTP methods.
- **Frontend terminal (`frontend/`):** React 19 + TypeScript + Vite 8 + MUI 9 + Lightweight Charts 5 terminal communicating over Vite's same-origin API proxy on loopback (`127.0.0.1:4180`). [`frontend/vite.config.ts`](../frontend/vite.config.ts) hardens local panel reads (`O_NOFOLLOW`, regular-file / `nlink === 1` checks, 2 MiB cap, and root containment). Workspaces cover **Forex** and **India** (NSE/BSE); see [MARKET_WORKSPACES.md](MARKET_WORKSPACES.md).
- **Persistence & market data:**
  - **Portable / test profile:** SQLite (WAL mode, foreign keys, `synchronous=FULL`, `5000 ms` busy timeout) for both the fixed-point catalog and research store (`storage/` and `storage/research` by default, overridden by `TRADEFORGE_STORAGE` / `TRADEFORGE_DATA_DIR`).
  - **Migrated Windows profile:** Local PostgreSQL 16 (loopback port `55432`, WSL 2) managed via [`tradeforge/postgres.py`](../tradeforge/postgres.py); see [postgresql.md](postgresql.md).
  - **Time-series archives:** PyArrow writes Zstandard-compressed Parquet candle/tick partitions and Polars scans them. The catalog serializes publication under the writer lock; backup and restore procedures live in [FOREX_LAB.md](FOREX_LAB.md#backup-recovery-and-rollback) and [postgresql.md](postgresql.md#backups-and-recovery).
- **Secrets & credentials:** Scoped environment variables (including `TRADEFORGE_OPENAI_API_KEY` exclusively, with no `OPENAI_API_KEY` fallback) and Windows DPAPI vaults with regular-file, link-count, identity, and byte-limit validation; see [CREDENTIAL_MIGRATION.md](CREDENTIAL_MIGRATION.md) and [CONNECTED_MARKETS.md](CONNECTED_MARKETS.md).
- **Workers & supervision:** Background tick recording ([MARKET_DATA_ENGINE.md](MARKET_DATA_ENGINE.md)), signal monitoring ([RECORDING_SIGNAL_MONITOR.md](RECORDING_SIGNAL_MONITOR.md)), forward paper testing ([FORWARD_TESTING.md](FORWARD_TESTING.md)), and operations jobs ([OPERATIONS.md](OPERATIONS.md)) run inside the local API process. Optional Windows supervision and the independent health reader are documented in [SUPERVISOR.md](SUPERVISOR.md) and [SERVICE_HEALTH.md](SERVICE_HEALTH.md).
