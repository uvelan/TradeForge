"""The decision and later settlement are independently versioned."""

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from research_backend.app.markets.research_contracts import CoverageQuery, CoverageReport, Decision, Outcome

SIGNAL = dict(
    venue="NSE", symbol="ABC", provider_revision="a" * 64, definition="demo.v1",
    clock="RECEIVED", available_ms=100, cutoff_ms=100, feature_digest="b" * 64, side="BUY",
)


def test_later_missing_exit_cannot_rewrite_the_morning_decision():
    original = Decision(**SIGNAL)
    ref = original.fingerprint()
    unresolved = Outcome(decision_id=ref, status="UNRESOLVED", net_paise=None, reason="EXIT_GAP")
    flat = Outcome(decision_id=ref, status="SETTLED", net_paise=0)
    assert flat.fingerprint() != unresolved.fingerprint()
    assert Decision.model_validate_json(original.model_dump_json()).fingerprint() == ref
    assert Decision(**dict(reversed(list(SIGNAL.items())))).fingerprint() == ref
    assert Decision(**dict(SIGNAL, clock="PUBLISHED")).fingerprint() != ref
    with pytest.raises(ValidationError):
        Outcome(decision_id=ref, status="UNRESOLVED", net_paise=0, reason="EXIT_GAP")


@pytest.mark.parametrize("change", [
    {"order_authority": True}, {"version": "v1"}, {"promotion": "LIVE"},
    {"available_ms": 101}, {"side": None}, {"exit_ms": 105}, {"feature_digest": "bad"},
])
def test_invalid_or_future_evidence(change):
    with pytest.raises(ValidationError):
        Decision(**dict(SIGNAL, **change))


def test_canonical_coverage_query_and_provider_scope():
    args = dict(venue="NSE", provider="UPSTOX", start="2025-01-07", end="2025-01-08")
    assert CoverageQuery(**args, symbols=["B", "A"]).symbols == ["A", "B"]
    for invalid in ({"provider": "KITE_BSE"}, {"end": "2025-02-30"}, {"symbols": ["A", "A"]}):
        with pytest.raises(ValidationError):
            CoverageQuery(**(args | {"symbols": ["A"]} | invalid))


def test_schema_matches_versioned_models():
    path = Path(__file__).parents[2] / "docs/research/research-v2.schema.json"
    assert json.loads(path.read_text(encoding="utf-8")) == TypeAdapter(
        CoverageReport | Decision | Outcome
    ).json_schema()
