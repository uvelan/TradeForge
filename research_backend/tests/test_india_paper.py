from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import HTTPException, Response

from research_backend.app import india_paper as view
from scripts import india_book as ledger, india_paper as desk, india_signals as signals

DAY = date(2026, 12, 24)
T = signals.opening(DAY) + 31*60000
SYMBOL = "INFY"


def candidate(venue):
    return SimpleNamespace(venue=venue, sha=venue+"-sha", through="2026-12-23",
                           info={"sha256":venue+"-sha"}, threshold=.3 if venue=="NSE" else -10,
                           score=lambda *args: {30:.31 if venue=="NSE" else -9.9})


def quote(venue, at):
    return {SYMBOL:dict(venue=venue, symbol=SYMBOL, observed=at, trade_ms=at, bid=10000, ask=10002)}


def signalled(venue):
    c = candidate(venue)
    book = ledger.empty(c, DAY)
    for _ in range(2):
        ledger.scan(book, c, DAY, 30, ({}, {(venue,SYMBOL):object()}), T+100)
    assert book["signals"] == 1
    return book


@pytest.mark.parametrize("venue", signals.VENUES)
def test_fill_mark_settle_and_recover(venue, tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "regular", lambda *_:True)
    c = candidate(venue)
    book = signalled(venue)
    ledger.advance(book, quote(venue, T), T+300, market_open=True)
    assert not book["trades"]
    desk.publish(tmp_path, c, book, "NORMAL_OPEN", quote(venue,T+500), 10, T+600)
    book = desk.load_book(tmp_path, c, DAY)
    assert len(book["trades"]) == 1
    snap = desk.read(tmp_path/(venue+".json"))
    assert snap["paper_only"] and not snap["order_authority"]
    trade = snap["live"]["trades"][0]
    assert trade["buy"] == 10002 and trade["mark"] == 10000
    assert snap["live"]["floating"] == -2-trade["fees"]
    assert ledger.project(book, quote(venue,T+500), T+20000)["floating"] is None
    due = T+15*60000
    later = quote(venue, due)
    later[SYMBOL].update(bid=10102, ask=10104)
    for _ in range(2):
        desk.publish(tmp_path, c, book, "NORMAL_OPEN", later, 10, due+10)
    assert len(book["trades"]) == 1
    t = book["trades"][0]
    assert t["realized"] == 100-t["fees"] and t["closed_ms"]==due
    assert desk.load_book(tmp_path, c, DAY+timedelta(days=1))["trades"] == []
    assert desk.read(tmp_path/(venue+"-"+str(DAY)+".json"))["trades"] == [t]


@pytest.mark.parametrize("changes", [dict(venue="BSE"),dict(symbol="TCS"),dict(bid=10003),
                                     dict(observed=T+2000),dict(trade_ms=T-15000),dict(bid=0)])
def test_reject_wrong_identity_or_bad_quote(changes):
    book = signalled("NSE")
    q = quote("NSE", T+400)
    q[SYMBOL].update(changes)
    ledger.advance(book, q, T+500, market_open=True)
    assert not book["trades"]


def test_closed_or_late_quotes_never_recreate_trades():
    for active, at in ((False,T+500),(True,T+60000)):
        book = signalled("NSE")
        ledger.advance(book, quote("NSE",at), at, market_open=active)
        assert not book["trades"] and book["blocked"]==1
    book = ledger.empty(candidate("NSE"), DAY)
    for at in (T-1,T+45000):
        ledger.scan(book, candidate("NSE"), DAY, 30, ({}, {("NSE",SYMBOL):object()}), at)
    assert not book["decisions"]


def test_replay_separate_and_wrong_venue_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(view,"ROOT",tmp_path)
    c = candidate("BSE")
    bars = np.ones((360,6), dtype=np.int64)*10000
    record = ledger.replay(c, DAY, ({},{("BSE",SYMBOL):bars}))
    desk.write(tmp_path/"BSE-replay.json",dict(record,venue="BSE"))
    desk.publish(tmp_path,c,ledger.empty(c, DAY),"CLOSING_END",{},10,T)
    snap = view.snapshot("BSE",Response())
    assert not snap["live"]["trades"] and len(snap["replay"]["trades"])==1
    desk.write(tmp_path/"NSE.json",snap)
    with pytest.raises(HTTPException):
        view.snapshot("NSE",Response())
    with pytest.raises(ValueError):
        desk.parse_quotes("NSE",{"x":{"instrument_token":"BSE_EQ|wrong","symbol":"INFY"}})


def test_live_features_cannot_see_future_bars():
    class Model:
        def predict(self, x, num_threads):
            assert x.shape[1] == 14
            return x.sum(axis=1)
    model=SimpleNamespace(model=Model())
    bars=np.full((360,6),10000,dtype=np.int64)
    idx={s:np.arange(360)+10000 for s in signals.NAMES}
    score=lambda:signals.Candidate.score(model,SYMBOL,bars,idx,30)
    expected=score()
    assert list(expected)==[30]
    bars[31:,:]=30000
    for x in idx.values():
        x[31:]=1000
    assert score()==expected
