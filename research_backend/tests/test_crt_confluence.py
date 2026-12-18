"""Timing, peer integrity and nested-zone acceptance for Phase 3."""
from hashlib import sha256
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from research_backend.app import crt_confluence as model, crt_peers as peers
from research_backend.app.midnight_market import Bar
from research_backend.app.three_candle_backtest import build_bars
from research_backend.app.three_candle_crt import Setup


def bar(t, low, high=130, o=120, c=120):
    return Bar(t, o, high, low, c, 1)


def example(short=False, decision=15, missing=None, mismatch=None, invalid=None):
    # Lows at 2 and 8. Pivot 8 known at 11, matching ends at 13, SMT at 14.
    def candle(i, low):
        if short:
            return bar(i, 110, 240-low)
        return bar(i, low)

    primary = [candle(i, {2:100, 8:95}.get(i, 115)) for i in range(17)]
    reference = {b.t:b for b in primary}
    peer = {i:candle(i, {2:100, 8:105}.get(i, 115)) for i in range(17)}
    if missing is not None:
        del peer[missing]
    if mismatch is not None:
        reference[mismatch] = candle(mismatch, 110)
    if invalid is not None:
        peer[invalid] = candle(invalid, 90)
    base = dict(start=10, raid={"t":6}, first={"l":99,"h":141},
                direction="short" if short else "long", confirmed=decision)
    return peers.check(base, primary[:10], primary[10:], 1, reference, peer)


@pytest.mark.parametrize("short", [False, True])
def test_prior_smt_requires_the_matching_window_and_an_extra_close(short):
    proof = example(short)
    assert proof["reason"] == "passed" and proof["sweep"] == 8
    assert proof["event"]["confirmed_at"] == 14
    assert proof["event"]["direction"] == ("bearish" if short else "bullish")
    assert example(short, decision=14)["reason"] == "no_prior_smt"
    assert example(short, decision=13)["reason"] == "no_prior_smt"
    assert example(short, invalid=14)["reason"] == "no_prior_smt"
    assert example(short, invalid=15) == proof
    assert example(short, missing=15) == proof
    assert example(short, missing=7)["reason"] == "peer_gap"
    assert example(short, mismatch=14)["reason"] == "clock_mismatch"


def test_missing_and_tampered_peer_reference(tmp_path):
    meta, left, right = peers.load(tmp_path, peers.DEMO, "GBPUSD", 900)
    assert not meta["available"] and meta["symbol"] == "EURUSD" and not left and not right
    path = tmp_path/"EURUSD.parquet"
    pq.write_table(pa.Table.from_pylist([bar(i*900, 115).record() for i in [0,1,2,3,4,6,7]]), path)
    files = {"EURUSD": dict(rows=7, sha256=sha256(path.read_bytes()).hexdigest())}
    assert list(peers.candles(tmp_path,"EURUSD",files,3600)) == [0]
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="checksum"):
        peers.candles(tmp_path,"EURUSD",files,3600)


def test_peer_coverage_requires_a_shared_complete_bar_in_requested_dates(tmp_path, monkeypatch):
    manifest = dict(feed=peers.DEMO, broker_clock="Europe/Helsinki", basis="M15 bid integer 1e-5", files={})
    (tmp_path/"manifest.json").write_text(json.dumps(manifest))
    streams = {"GBPUSD":{0:bar(0,105),900:bar(900,110)}, "EURUSD":{900:bar(900,100)}}
    monkeypatch.setattr(peers, "candles", lambda root,symbol,files,step: streams[symbol])
    for start,end in ((0,900),(1800,2700),(0,1799)):
        meta,left,right = peers.load(tmp_path,peers.DEMO,"GBPUSD",900,start=start,end=end)
        assert not meta["available"] and not left and not right
    meta,_,_ = peers.load(tmp_path,peers.DEMO,"GBPUSD",900,start=900,end=1800)
    assert meta["available"] and meta["shared_bars"] == 1
    streams["EURUSD"].clear()
    assert not peers.load(tmp_path,peers.DEMO,"GBPUSD",3600)[0]["available"]


def test_rejected_smt_never_inherits_an_execution():
    base = dict.fromkeys(model.FIELDS, 1)
    base.update(confirmed=15, status="target", entry=100, r=3, fill_ms=20000)
    rejected = model.gate(base, {"LEVEL":base}, {"reason":"no_prior_smt"})
    assert set(rejected) == set(model.KINDS)
    for c in rejected.values():
        assert c["intermediate"] == 15 and c["status"] == "no_prior_smt"
        assert not {"entry","confirmed","fill_ms","r"}.intersection(c)


def test_child_uses_history_but_cannot_confirm_on_middle_close():
    p = Setup(1,bar(1,100),bar(2,99,140),bar(3,95))
    base = dict(confirmed=360, session="2026-01-05", start=0, direction="long",
                key_time=1, key=100, first=p.first.record(), raid=p.raid.record(),
                stop=p.stop, target=p.target)
    bars = [bar(0,110,c=115),bar(180,114,o=115,c=121),
            bar(360,116,o=121,c=117),bar(540,115,o=117,c=123)]
    q = np.array([[720000,120,121],[720001,120,121],[720002,140,141]])
    case = model.refine(p, base, ([],bars,q,180,None), 14400,"CISD")["LEVEL"]
    assert case["confirmed"] == 720 and case["intermediate"] == 360
    assert case["entry"] == 121 and case["fill_ms"] == 720001
    assert case["status"] == "target"
    blocked = model.refine(p, base, ([],bars,q,180,None), 14400,"CISD",touched=720)["LEVEL"]
    assert blocked["status"] == "no_confirmation"


def test_nested_gap_is_fresh_and_return_must_follow_formation():
    high = [bar(0,95,100,96,97),bar(1,96,118,97,117),bar(2,110),
            bar(3,108),bar(4,104)]
    assert model.parent_gap(high, 1, 1)["formed"] == 3
    assert model.parent_gap(high+[bar(5,100)], 1, 1) is None
    z = dict(formed=360,lower=105,upper=110,kind="FVG")
    variants = {"OB":{}, "FVG":{"zone":z}}
    assert model.parent_touch(variants,[bar(180,106)],180,1) is None
    assert model.parent_touch(variants,[bar(360,106)],180,1)["touched"] == 540
    assert model.parent_touch(variants,[bar(360,95,c=100),bar(540,108)],180,1) is None


def test_missing_three_minute_bar_stops_even_inside_five_minute_tolerance():
    q = np.array([[170000,110,111],[361000,90,91]])
    prefix, bars, gap = build_bars(q,0,540,180)
    assert len(prefix) == len(bars) == 1 and gap == 360000
