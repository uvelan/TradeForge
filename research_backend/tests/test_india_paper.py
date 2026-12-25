import asyncio
from datetime import date, timedelta
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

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
                           info=dict(sha256=venue+"-sha", id="test", threshold=.3, unit="probability",
                                     audit_end="2026-12-23", audit_bps=None),
                           threshold=.3 if venue=="NSE" else -10,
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
def test_fill_mark_settle_and_recover(venue, tmp_path):
    c = candidate(venue)
    book = signalled(venue)
    ledger.advance(book, quote(venue, T), T+300, market_open=True)
    assert not book["trades"]
    desk.publish(tmp_path, c, book, "NORMAL_OPEN", quote(venue,T+500), 10, T+600, session=True)
    book = desk.load_book(tmp_path, c, DAY)
    assert len(book["trades"]) == 1
    snap = desk.read(tmp_path/(venue+".json"))
    assert snap["paper_only"] and not snap["order_authority"]
    trade = snap["live"]["trades"][0]
    assert trade["buy"] == 10002 and trade["mark"] == 10000
    update = quote(venue, T+9500)
    update[SYMBOL]["trade_ms"] = T+500
    assert ledger.project(book,update,T+9500)["trades"][0]["mark_until_ms"] == T+10500
    assert snap["live"]["floating"] == -2-trade["fees"]
    assert ledger.project(book, quote(venue,T+500), T+20000)["floating"] is None
    due = T+15*60000
    later = quote(venue, due)
    later[SYMBOL].update(bid=10102, ask=10104)
    for _ in range(2):
        desk.publish(tmp_path, c, book, "NORMAL_OPEN", later, 10, due+10, session=True)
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
    snap["replay"]["venue"] = "NSE"
    desk.write(tmp_path/"BSE.json",snap)
    assert view.snapshot("BSE",Response())["replay"] is None
    del snap["live"]["trades"]
    desk.write(tmp_path/"BSE.json",snap)
    with pytest.raises(HTTPException):
        view.snapshot("BSE",Response())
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


@pytest.mark.parametrize("raw", [b"null", b"{}", b"[]", b"{"])
def test_damaged_state_cannot_reset_book(tmp_path, raw):
    path = tmp_path/"NSE-state.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        desk.load_book(tmp_path, candidate("NSE"), DAY)
    assert path.read_bytes() == raw


def test_held_listing_cannot_reopen_on_delayed_exit():
    book = signalled("NSE")
    ledger.advance(book,quote("NSE",T+500),T+500,market_open=True)
    due = T+15*60000
    ledger.advance(book,quote("NSE",due-10),due+10,market_open=True)
    model = candidate("NSE")
    model.score = lambda *_: {45:.99}
    ledger.scan(book,model,DAY,45,({}, {("NSE",SYMBOL):object()}),due+100)
    ledger.advance(book,quote("NSE",due+500),due+500,market_open=True)
    assert len(book["trades"]) == 1 and book["trades"][0]["closed_ms"] == due+500
    assert book["blocked"] == 1


@pytest.mark.parametrize("damage", ["stale","overflow"])
def test_bad_replay_does_not_hide_live_trade(tmp_path,monkeypatch,damage):
    monkeypatch.setattr(view,"ROOT",tmp_path)
    model = candidate("BSE")
    replay = ledger.project(ledger.empty(model,DAY),{},T)
    path = tmp_path/"BSE-replay.json"
    if damage=="stale":
        replay["model"] = dict(model.info,sha256="old-model")
        desk.write(path,replay)
    else:
        path.write_text(json.dumps(replay).replace('"realized": 0', '"realized": 1e999'))
    desk.publish(tmp_path,model,signalled("BSE"),"NORMAL_OPEN",quote("BSE",T+500),10,T+600,session=True)
    result = view.snapshot("BSE",Response())
    assert result["replay"] is None and len(result["live"]["trades"]) == 1


def test_calendar_requires_explicit_hours(monkeypatch):
    monkeypatch.setattr(desk,"_verified_days",{})
    monkeypatch.setattr(desk.calendar,"schedule",lambda *_: None)
    start = signals.opening(DAY)
    row = dict(exchange="BSE",start_time=start,end_time=start+375*60000)
    fetch = AsyncMock(side_effect=[[],[row,row],[dict(row,exchange="NSE")],[row]])
    monkeypatch.setattr(desk.sources,"fetch",fetch)
    assert [asyncio.run(desk.regular("BSE",DAY)) for _ in range(5)] == [False,False,False,True,True]
    monkeypatch.setattr(desk.calendar,"schedule",lambda *_: SimpleNamespace(closed=True))
    assert not asyncio.run(desk.regular("BSE",DAY))


@pytest.mark.parametrize("family,unit", [("classifier","probability"),("smooth","probability"),
                                         ("returns","bps"),("stable_returns","bps"),("unknown",None)])
def test_candidate_contract(tmp_path,monkeypatch,family,unit):
    folder = tmp_path/"NSE"
    folder.mkdir()
    features = list(signals.FEATURES + signals.CONTEXT)
    fold = "2026-11-01"
    (folder/(fold+".txt")).write_bytes(b"test")
    last = dict(fold=fold,train_end="2025-12-01",valid_start="2026-01-01",valid_end="2026-10-31",
                test_end="2026-12-23", model_sha256=hashlib.sha256(b"test").hexdigest(),config_id=family+"-0.9",
                candidate=dict(rounds=2,threshold=.31,mean_net_bps=None))
    report = dict(final_audit=last,venue="NSE",provider="UPSTOX",diagnostic_only=True,order_authority=False,
                  promoted=False,broad=signals.BROAD,mappings=signals.MAPPING,features=features,
                  model_grid=signals.MODELS,validation_quantiles=signals.QUANTILES)
    (folder/"report.json").write_text(json.dumps(report))
    objective = "binary" if unit=="probability" else "regression"
    fake = SimpleNamespace(feature_name=lambda:features,current_iteration=lambda:2,
                           dump_model=lambda:dict(objective=objective))
    monkeypatch.setattr(signals.lgb,"Booster",lambda **_: fake)
    if unit is None:
        with pytest.raises(ValueError):
            signals.Candidate(tmp_path,"NSE")
    else:
        assert signals.Candidate(tmp_path,"NSE").unit == unit


def test_healthy_exit_during_slow_exchange_and_candle_load(tmp_path,monkeypatch):
    book = signalled("NSE")
    ledger.advance(book,quote("NSE",T+500),T+500,market_open=True)
    desk.write(tmp_path/"NSE-state.json",book)
    (tmp_path/"NSE-replay.json").write_bytes(b"{")
    due = T+15*60000
    now = [due]
    sleep = asyncio.sleep

    async def scenario():
        started = asyncio.Event()
        done = asyncio.Event()

        async def delayed(*_):
            started.set()
            await asyncio.Event().wait()

        async def observe(venue):
            if venue=="BSE":
                await asyncio.Event().wait()
            stamp = due-10 if now[0]==due else now[0]
            return "NORMAL_OPEN",quote(venue,stamp),10

        async def tick(_):
            await started.wait()
            if now[0] > due:
                done.set()
                await asyncio.Event().wait()
            now[0] += 4000
            await sleep(0)

        monkeypatch.setattr(desk,"Candidate",lambda _,v:candidate(v))
        monkeypatch.setattr(desk.providers,"now",lambda:now[0])
        monkeypatch.setattr(desk.providers,"load_upstox",lambda:None)
        monkeypatch.setattr(desk,"observe",observe)
        monkeypatch.setattr(desk,"regular",AsyncMock(return_value=True))
        monkeypatch.setattr(desk,"load_inputs",delayed)
        monkeypatch.setattr(desk.asyncio,"sleep",tick)
        workers = asyncio.create_task(desk.run_workers(None,tmp_path))
        try:
            await asyncio.wait_for(done.wait(),3)
        finally:
            workers.cancel()
            await asyncio.gather(workers,return_exceptions=True)

    asyncio.run(scenario())
    snap = desk.read(tmp_path/"NSE.json")
    assert snap["replay"] is None
    assert snap["live"]["trades"][0]["closed_ms"] == due+4000
