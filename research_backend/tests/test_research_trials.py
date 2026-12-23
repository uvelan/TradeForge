import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from test_research_lab import api, cash_api  # noqa: F401

from research_backend.app.markets import research_trials as trials
from research_backend.app.markets.contracts import digest


def manifest(**changes):
    opportunities = changes.pop("opportunities", [dict(symbol="TEST", cutoff=120, end=150)])
    body = dict(name="demo", feed="TEST", strategy="a"*64, panel=digest(opportunities),
                costs="b"*64, baseline="c"*64, stop_rule="finish once", thresholds={"n": 20},
                train_start=1, train_end=100, embargo_ms=20, horizon_ms=30, start=120, end=200,
                variants=["fast", "slow", "skipped"], opportunities=opportunities)
    return trials.Protocol.model_validate(body | changes)


def test_fx_discovery_does_not_double_count_all_pair_rollups():
    from scripts.research_replication import freeze
    feeds = freeze()["feeds"]
    assert [feeds[f]["closed"] for f in ("MetaQuotes", "Exness")] == [25, 22]
    for report in feeds.values():
        assert len(report["costs"]) == 4 and "All" not in report["costs"]
        assert report["examined"] == [("2021-12-18", "2026-12-17")]


def test_seal_before_read_and_failed_variants_are_not_erased(api):
    protocol = manifest()
    key = trials.register(protocol)
    def run(name, frozen):
        assert trials.inspect(key)["seal"]["variants"] == protocol.variants
        if name == "slow":
            raise RuntimeError("failed")
        if name == "skipped":
            return dict(status="DISCARDED", reason="low support")
        return dict(status="MEASURED", reason="complete", receipt=digest(frozen.model_dump()))
    trials.consume(key, run)
    report = trials.inspect(key)
    assert report["protocol"] == protocol.model_dump()
    assert [report["result"]["results"][v]["status"] for v in protocol.variants] == [
        "MEASURED", "FAILED", "DISCARDED"]
    with pytest.raises(HTTPException):
        trials.consume(key, run)
    with pytest.raises(HTTPException):
        trials.register(manifest(feed="test", name="another"))
    with pytest.raises(HTTPException):
        trials.register(manifest(feed="Exness"))


def test_failed_reader_cannot_reopen_a_period(api):
    key = trials.register(manifest())
    def kill(*args):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        trials.consume(key, kill)
    assert trials.inspect(key)["seal"] and not trials.inspect(key)["result"]
    with pytest.raises(HTTPException):
        trials.consume(key, kill)


def test_overlapping_labels_and_mutated_manifests_are_rejected():
    for changes in (dict(train_end=101), dict(panel="f"*64), dict(variants=["x", "x"]),
                    dict(opportunities=[dict(symbol="TEST", cutoff=i, end=i+30) for i in (120, 140)])):
        with pytest.raises(ValidationError):
            manifest(**changes)
