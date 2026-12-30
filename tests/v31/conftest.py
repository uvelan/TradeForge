"""Synthetic fixtures only. Never inherit a provider or production database connection."""
import pytest


@pytest.fixture(autouse=True)
def isolate_research(monkeypatch, tmp_path):
    for key in ("TF_PG_DSN", "DATABASE_URL", "OPENAI_API_KEY", "UPSTOX_ACCESS_TOKEN", "UPSTOX_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(tmp_path))
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "research"))
