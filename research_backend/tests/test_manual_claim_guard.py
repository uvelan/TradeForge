"""Verify the client fixture's first claim without starting an app or executor."""

import pytest


@pytest.fixture
def first_claim(monkeypatch):
    from fastapi.testclient import TestClient

    from research_backend.app import historical_strategy_worker as worker

    calls = []

    def enter(client):
        calls.append(worker.claim("probe"))
        return client

    monkeypatch.setattr(worker, "claim", lambda _: "ordinary")
    monkeypatch.setattr(TestClient, "__enter__", enter)
    monkeypatch.setattr(TestClient, "__exit__", lambda *_: None)
    return calls


def test_manual_claims_suppressed_before_client_entry(first_claim, client, manual_historical_claims):
    assert first_claim == [None]


def test_normal_client_keeps_worker_claims(first_claim, client):
    assert first_claim == ["ordinary"]
