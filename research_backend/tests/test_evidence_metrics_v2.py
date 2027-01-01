"""Offline instrumentation contract. No live reader, provider or event loop."""

import json

import pytest

from research_backend.app import evidence_metrics_v2 as metrics


def test_market_scope_matches_reader_contract():
    from research_backend.app import contracts_v2

    assert metrics.Market == contracts_v2.Market


def test_fixed_case_and_model_dispositions():
    meter = metrics.EvidenceMetrics("FX")
    expected = {
        "eligible_cases",
        "completions",
        "structured_failures",
        "timeouts",
        "cache_hits",
        "missing_providers",
        "accepted_evidence",
        "changed_decisions",
        "not_requested",
        "no_qualifying_setup",
        "unavailable",
        "expired",
    }
    for name in expected:
        meter.record("FX", name)
    assert meter.snapshot("FX")["counts"] == dict.fromkeys(expected, 1) | {"model_requests": 0}
    meter.record("FX", "expired")
    counts = meter.snapshot("FX")["counts"]
    assert counts["expired"] == 2 and counts["unavailable"] == 1


def test_scoped_counters_and_detached_snapshots():
    current = metrics.EvidenceMetrics("INDIA")
    other = metrics.EvidenceMetrics("INDIA")
    current.record("INDIA", "eligible_cases")
    copy = current.snapshot("INDIA")
    copy["counts"]["eligible_cases"] = 77
    copy["latency"]["reader"]["samples"] = 55
    assert other.snapshot("INDIA")["counts"]["eligible_cases"] == 0
    assert current.snapshot("INDIA")["counts"]["eligible_cases"] == 1
    assert current.snapshot("INDIA")["latency"]["reader"]["samples"] == 0
    with pytest.raises(PermissionError):
        current.snapshot("FX")
    with pytest.raises(PermissionError):
        current.record("FX", "eligible_cases")
    with pytest.raises(PermissionError), current.measure("FX", "model"):
        pytest.fail("Cross-market dispatch")
    assert current.snapshot("INDIA")["counts"]["model_requests"] == 0


def test_measures_each_request_and_preserves_failures(monkeypatch):
    meter = metrics.EvidenceMetrics("FX")
    clock = iter([0, 1_000_000, 1_000_001, 2_000_002, 5, 120_000_000_006])
    monkeypatch.setattr(metrics, "monotonic_ns", lambda: next(clock))
    with meter.measure("FX", "model"):
        assert meter.snapshot("FX")["counts"]["model_requests"] == 1
        meter.record("FX", "completions")
    with pytest.raises(TimeoutError, match="original"), meter.measure("FX", "model"):
        meter.record("FX", "timeouts")
        raise TimeoutError("original")
    with meter.measure("FX", "model"):
        meter.record("FX", "structured_failures")
    data = meter.snapshot("FX")
    assert data["counts"]["model_requests"] == 3
    assert all(data["counts"][key] == 1 for key in ("timeouts", "completions", "structured_failures"))
    timing = data["latency"]["model"]
    assert timing["samples"] == sum(timing["bins"]) == 3
    assert len(timing["bins"]) == len(data["bounds_ms"]) + 1
    assert timing["bins"][:2] == (1, 1) and timing["bins"][-1] == 1
    assert timing["max_ns"] == 120_000_000_001
    assert timing["total_ns"] == 120_002_000_002
    assert not data["saturated"] and "original" not in json.dumps(data)


def test_nested_case_and_reader_have_separate_clocks(monkeypatch):
    meter = metrics.EvidenceMetrics("INDIA")
    clock = iter([10, 13, 17, 21])
    monkeypatch.setattr(metrics, "monotonic_ns", lambda: next(clock))
    with meter.measure("INDIA", "case"):
        with meter.measure("INDIA", "reader"):
            meter.record("INDIA", "cache_hits")
    data = meter.snapshot("INDIA")
    assert data["latency"]["case"]["total_ns"] == 11
    assert data["latency"]["reader"]["total_ns"] == 4
    assert data["latency"]["model"]["samples"] == data["counts"]["model_requests"] == 0


def test_bad_clock_and_bounded_aggregates(monkeypatch):
    clock = iter([10, 9, 0, 4, 10, 14])
    monkeypatch.setattr(metrics, "monotonic_ns", lambda: next(clock))
    monkeypatch.setattr(metrics, "_MAX", 2)
    meter = metrics.EvidenceMetrics("INDIA")
    for _ in range(3):
        with meter.measure("INDIA", "reader"):
            meter.record("INDIA", "unavailable")
    data = meter.snapshot("INDIA")
    reader = data["latency"]["reader"]
    assert reader["clock_errors"] == 1 and reader["samples"] == sum(reader["bins"]) == 2
    assert data["saturated"] and data["counts"]["unavailable"] == reader["total_ns"] == reader["max_ns"] == 2


@pytest.mark.parametrize("value", ["prompt or secret", "EURUSD", "model_requests", None, {}, True])
def test_unknown_dimensions_rejected_without_echo(value):
    meter = metrics.EvidenceMetrics("FX")
    before = meter.snapshot("FX")
    with pytest.raises(ValueError, match="^Unknown market$"):
        metrics.EvidenceMetrics(value)
    with pytest.raises(ValueError, match="^Unknown evidence event$"):
        meter.record("FX", value)
    with pytest.raises(ValueError, match="^Unknown evidence stage$"), meter.measure("FX", value):
        pytest.fail("Unexpected work")
    assert meter.snapshot("FX") == before
