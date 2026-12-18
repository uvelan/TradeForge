"""Native Midnight model checks using local, invented integer books only."""
from dataclasses import replace
from datetime import UTC, date, datetime
import json

import pytest

from research_backend.app import midnight_live
from research_backend.app import parity_midnight as parity
from research_backend.app.parity_midnight_inputs import sample


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Parity cannot use a local broker session or read an operator manifest")
    monkeypatch.setattr(midnight_live, "snapshot", forbidden)
    monkeypatch.setattr(midnight_live, "source_inputs", forbidden)


def test_all_native_variants_match_meaningful_execution_and_vetoes():
    rows = parity.verify()
    assert json.loads(json.dumps(rows, allow_nan=False)) == rows
    assert all(r["history"] == r["stream"] and len(r["inputs"]) == 64 for r in rows)
    assert len({r["inputs"] for r in rows}) == len(rows)
    for variant in parity.VARIANTS:
        group = {r["case"]:r["history"] for r in rows if r["ref"]=="midnight/"+variant}
        fill = group["Limit retest"]
        expected = 133040 if variant in ("strict","baseline") else 132980
        assert fill["decision"]=="SELL" and fill["price"]==fill["limit"]==expected
        assert fill["activation_ms"] == fill["decision_ms"]+1
        assert fill["fill_ms"] == fill["decision_ms"]+350 and fill["scale"]==100000
        assert fill["quote_price"] == expected+2 and fill["reason"]=="FILLED"
        veto = group["Insufficient volume"]
        assert veto["decision"]=="REJECTED" and veto["reason"]=="VOLUME_NOT_ABOVE_MEDIAN"
        assert veto["decision_ms"]==fill["decision_ms"]-180000 and not veto["activation_ms"]
        assert group["Before decision"]["decision"]=="WAIT"
        stop = group["Stop before fill"]
        assert stop["reason"]=="STOP_BEFORE_FILL" and stop["outcome_ms"]==fill["fill_ms"]
        assert stop["price"] is stop["fill_ms"] is None
        if variant!="baseline":
            assert group["Stale pending order"]["outcome_ms"]==fill["decision_ms"]+5001
            assert group["Late news publication"]["reason"]=="NEWS_BLACKOUT"
        else:
            assert group["Missing execution quotes"]["reason"]=="QUOTE_GAP"
        if variant in ("external","context","sequential"):
            buy = group["Long ask retest"]
            assert buy["decision"]=="BUY" and buy["price"]==133020 and buy["quote_price"]==133018


def test_ordered_ties_and_an_unexecutable_bid_touch():
    original = sample("context", branch="long")
    yes = parity.compare(original, "ask")
    last = original.ticks[-1]
    # The bid touched the buy limit. Only the second ask at this same ms executes.
    assert original.ticks[-2][0] == last[0]
    assert original.ticks[-2][1] < yes["history"]["limit"] < original.ticks[-2][2]
    assert yes["stream"]["quote_index"] == len(original.ticks)-1
    swapped = replace(original, ticks=original.ticks[:-2]+(last,original.ticks[-2]))
    assert parity.streamed(swapped)["quote_index"] == len(original.ticks)-2
    no = parity.compare(replace(original, ticks=original.ticks[:-1]), "bid")
    assert no["history"] == no["stream"] and no["inputs"] != yes["inputs"]
    assert no["stream"]["fill_ms"] is None and no["stream"]["reason"] == "PENDING"


def test_live_prefix_no_archive_evaluation_or_future_quote(monkeypatch):
    tape = sample("sequential")
    expected = parity.historical(tape)
    seen = []
    detector = parity.midnight_detector.detect

    def inspect(symbol, day, minutes, q, previous, cfg, rules, variant, cutoff, calendar):
        seen.append(cutoff)
        assert all(t <= cutoff for t in minutes) and q[-1,0] <= cutoff*1000
        return detector(symbol, day, minutes, q, previous, cfg, rules, variant, cutoff, calendar)

    monkeypatch.setattr(parity.midnight_detector, "detect", inspect)
    monkeypatch.setattr(parity.midnight_backtest, "evaluate", lambda *_: pytest.fail("No archive calls"))
    assert parity.streamed(tape)==expected
    assert seen == list(range(tape.arm, tape.cutoff, 180))
    before = replace(tape, cutoff=tape.cutoff-2)
    clipped = replace(before, ticks=tuple(row for row in tape.ticks if row[0]<=before.cutoff*1000))
    assert parity.streamed(before)==parity.streamed(clipped)


def test_independent_execution_detects_wrong_historical_price(monkeypatch):
    def altered(*args):
        simulate(*args)
        for case in args[0]:
            for event in case["events"]:
                if event["state"]=="filled":
                    event["price"] += 1
    simulate = parity.midnight_backtest.simulate
    monkeypatch.setattr(parity.midnight_backtest, "simulate", altered)
    row = parity.compare(sample("strict"), "mutated execution")
    assert row["history"]["price"] == row["stream"]["price"]+1


def test_news_is_known_only_at_publication_and_can_cancel_before_retest():
    from research_backend.app.parity_midnight_inputs import _calendar
    tape = sample("strict","stale")
    event = tape.cutoff-4
    updated = replace(tape, calendar=_calendar(parity.stamp(tape.day), event))
    prior = replace(updated, cutoff=event-1)
    assert parity.streamed(prior)==parity.historical(prior)==parity.historical(replace(prior,calendar=tape.calendar))
    assert parity.streamed(prior)["reason"]=="PENDING"
    final = parity.streamed(updated)
    assert final == parity.historical(updated)
    assert final["reason"]=="NEWS_BLACKOUT" and final["outcome_ms"]==event*1000 and final["fill_ms"] is None


def test_synthetic_monitor_uses_only_contemporaneous_submissions():
    raw = sample("strict")
    at = raw.cutoff-1
    left = replace(raw, cutoff=at)
    # A peer that won't ultimately fill can still attest an on-time submission.
    peer = replace(sample("strict","stop",shift=100), cutoff=at)
    for ms, status in ((at*1000,"PEER_CONFIRMED"), (at*1000+1,"PEER_UNAVAILABLE"), (None,"PEER_UNAVAILABLE")):
        pair = parity.confirmation(left, peer, ms, "confirmation")
        assert pair["history"] == pair["stream"]
        assert pair["history"]["reason"] == status
        assert pair["stream"]["price"] is None
    veto = replace(sample("strict","volume"), cutoff=at)
    assert parity.confirmation(left, veto, at*1000, "veto")["stream"]["decision"]=="WAIT"
    with pytest.raises(ValueError):
        parity.confirmation(left, peer, at*1000-1, "impossible")


def test_backdated_calendar_receipt_is_excluded_from_both_paths():
    tape = sample("strict", "news")
    source = tape.calendar["sources"][-1]
    source["retrieved_utc"] = datetime.fromtimestamp(tape.cutoff+1, UTC).isoformat()
    for adapter in (parity.historical, parity.streamed):
        with pytest.raises(ValueError, match="contemporaneous"):
            adapter(tape)


@pytest.mark.parametrize("day,hour", [(date(2026,1,12),7),(date(2026,6,8),6)])
def test_new_york_clock_is_not_a_fixed_utc_offset(day,hour):
    tape = sample("strict",day=day)
    result = parity.streamed(tape)
    assert result == parity.historical(tape)
    when = datetime.fromtimestamp(result["decision_ms"]/1000,UTC)
    assert when.date() == day and (when.hour,when.minute)==(hour,12)


def test_missing_external_target_and_reversed_clock_do_not_qualify():
    tape = sample("external")
    missing = replace(tape, previous=None, evening=())
    result = parity.streamed(missing)
    assert result == parity.historical(missing)
    assert result["decision"]=="REJECTED" and result["reason"]=="NO_TARGET"
    with pytest.raises(ValueError):
        parity.streamed(replace(tape,ticks=tuple(reversed(tape.ticks))))
    with pytest.raises(ValueError):
        parity.streamed(replace(tape,cutoff=tape.cutoff+180))
