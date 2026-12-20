"""Point-in-time checks for the screened historical replay."""
from datetime import date
import json

import pytest
from fastapi import HTTPException

from research_backend.app import agent_participation as filters
from research_backend.app.agent_replay import MINUTE
from research_backend.app.markets.contracts import digest


def setup_cash():
    bars = [[i*MINUTE,10000,10100,9900,10000,12000] for i in range(24)]
    bars[19][4] = 10100
    sector = {i*MINUTE: 50000 for i in range(24)}
    days = [{i*MINUTE:volume for i in range(24)} for volume in (5,8000,10000,16000,500000)]
    return dict(start=0,bars=bars,scale=100), ("Nifty IT",sector,days)


def test_cash_sector_return_median_rvol_and_liquidity_at_the_boundary():
    s, ctx = setup_cash()
    proof = {}
    assert filters.cash(s,19,proof,120,ctx) is None
    assert proof["excess_bps"] == pytest.approx(100)
    assert proof["rvol"] == 1.2 and proof["turnover"] == 120000000 and proof["participation"] == 1
    # Changing an unclosed bar or a later benchmark tick must have no effect.
    s["bars"][20][4] = ctx[1][20*MINUTE] = 1
    again = {}
    assert filters.cash(s,19,again,120,ctx) is None and again == proof
    assert filters.cash(s,19,{},121,ctx) == "liquidity"
    s["bars"][18][5] -= 1
    assert filters.cash(s,19,{},1,ctx) == "low_rvol"
    ctx[1][19*MINUTE] = 50500
    assert filters.cash(s,19,{},1,ctx) == "sector_weak"


def test_cash_incomplete_windows_and_low_turnover_do_not_pass():
    s, ctx = setup_cash()
    assert filters.cash(s,19,{},1,None) == "participation_missing"
    for b in s["bars"]:
        b[4] //= 2
    assert filters.cash(s,19,{},1,ctx) == "liquidity"
    del ctx[2][0][16*MINUTE]
    assert filters.cash(s,19,{},1,ctx) == "volume_gap"
    del ctx[1][10*MINUTE]
    assert filters.cash(s,19,{},1,ctx) == "sector_gap"


def test_volume_uses_previous_sessions_on_the_same_exchange(monkeypatch):
    visited = []
    def read(ticker,day,opening):
        visited.append((ticker,day.isoformat()))
        return {0:1}
    monkeypatch.setattr(filters,"_points",read)
    name, _, days = filters.context(dict(provider="YAHOO",venue="BSE",symbol="RELIANCE",
                                         start=0,day="2026-12-10"))
    assert name=="Nifty Energy" and len(days)==5
    assert visited==[("^CNXENERGY","2026-12-10")]+[("RELIANCE.BO","2026-12-"+d)
                                                     for d in ("09","08","07","04","03")]


def test_tampered_benchmark_is_rejected(tmp_path,monkeypatch):
    monkeypatch.setattr(filters.config,"MARKET_DIR",tmp_path)
    path = tmp_path/"replay-participation"/"^CNXIT"/"2026-12-10.json"
    path.parent.mkdir(parents=True)
    doc = dict(day="2026-12-10",ticker="^CNXIT",points=[[0,100]])
    doc["digest"] = digest(doc)
    doc["points"][0][1] = 200
    path.write_text(json.dumps(doc))
    with pytest.raises(HTTPException) as exc:
        filters._points("^CNXIT",date(2026,12,10),0)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("scale,quantity", [(100,1),(100000,1000)])
def test_clearance_uses_only_signal_time_estimate_for_both_directions(scale,quantity):
    s = dict(scale=scale)
    proof = dict(close=10011,edge=10000,estimate=12)
    assert filters.clearance(s,proof,quantity) == "clearance"
    proof["close"] = 9988
    assert filters.clearance(s,proof,quantity) is None and proof["clearance"] == 12
