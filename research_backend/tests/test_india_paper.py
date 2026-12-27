import asyncio
from datetime import date, timedelta
import hashlib
import json
import sqlite3
from contextlib import closing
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
    (folder/(fold+".ubj")).write_bytes(b"test")
    last = dict(fold=fold,train_end="2025-12-01",valid_start="2026-01-01",valid_end="2026-10-31",
                test_end="2026-12-23", model_sha256=hashlib.sha256(b"test").hexdigest(),config_id=family+"-0.9",
                candidate=dict(rounds=2,threshold=.31,mean_net_bps=None))
    report = dict(final_audit=last,venue="NSE",provider="UPSTOX",diagnostic_only=True,order_authority=False,
                  promoted=False,broad=signals.BROAD,mappings=signals.MAPPING,features=features,
                  model_grid=signals.MODELS,validation_quantiles=signals.QUANTILES)
    (folder/"report.json").write_text(json.dumps(report))
    objective = "binary" if unit=="probability" else "regression"
    fake = SimpleNamespace(feature_name=lambda:features,current_iteration=lambda:2,
                           objective=objective)
    monkeypatch.setattr(signals.boosting,"load",lambda *args, **kw: fake)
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

NEXT = DAY + timedelta(days=1)
NEXT_T = T + 86400000
DUE = T + 15*60000


def outage(folder):
    model = candidate("NSE")
    book = signalled("NSE")
    desk.publish(folder, model, book, "NORMAL_OPEN", quote("NSE", T+500), 10, T+600, session=True)
    desk.publish(folder, model, book, "UNAVAILABLE", {}, 0, signals.opening(DAY)+375*60000)
    return dict(kind="PAPER_EXIT", source_id="verified-1", venue="NSE", symbol=SYMBOL, day=str(DAY),
                model_sha256=model.sha, opened_ms=T+500, closed_ms=DUE, sell=None)


def test_outage_blocks_next_day_and_rejects_wrong_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(view, "ROOT", tmp_path)
    model = candidate("NSE")
    receipt = outage(tmp_path)
    book = desk.load_book(tmp_path, model, NEXT)
    desk.publish(tmp_path, model, book, "NORMAL_OPEN", quote("NSE", NEXT_T), 10, NEXT_T, session=True)
    snap = view.snapshot("NSE", Response())
    t = snap["live"]["trades"][0]
    assert snap["status"] == "UNRESOLVED" and t["exposure"] == "UNVERIFIED"
    assert t["closed_ms"] is t["realized"] is t["mark"] is None
    assert snap["live"]["reserved"] == t["buy"] and not snap["live"]["complete"]
    original = (tmp_path/"NSE-state.json").read_bytes()
    for changes in [dict(venue="BSE"), dict(symbol="TCS"), dict(day=str(NEXT)), dict(closed_ms=NEXT_T),
                    dict(closed_ms=DUE-1), dict(closed_ms=signals.opening(DAY)+375*60000),
                    dict(sell=0), dict(kind="QUOTE"), dict(model_sha256="wrong"), dict(source_id="")]:
        bad = dict(receipt, **changes)
        with pytest.raises(ValueError):
            desk.reconcile(tmp_path, model, bad, ledger.digest(bad), NEXT_T)
    with pytest.raises(ValueError):
        desk.reconcile(tmp_path, model, receipt, "wrong", NEXT_T)
    assert (tmp_path/"NSE-state.json").read_bytes() == original
    assert not (tmp_path/f"NSE-{DAY}.json").exists()


def test_archived_unpriced_reserve_restart_and_exactly_once_settlement(tmp_path, monkeypatch):
    monkeypatch.setattr(view, "ROOT", tmp_path)
    model = candidate("NSE")
    receipt = outage(tmp_path)
    assert desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    # Stop after archive creation, before the next day's first state write.
    book = desk.load_book(tmp_path, model, NEXT)
    path = tmp_path/f"NSE-{DAY}.json"
    archive = path.read_bytes()
    assert desk.load_book(tmp_path, model, NEXT) == book
    assert len(book["carry"]) == 1 and not book["trades"]
    assert not desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    ledger.scan(book, model, NEXT, 30, ({}, {("NSE","TCS"):object()}), NEXT_T+100)
    assert book["blocked"] == 1 and not ledger.pending_signals(book)
    desk.publish(tmp_path, model, book, "NORMAL_OPEN", quote("NSE", NEXT_T+200), 10, NEXT_T+200, session=True)
    snap = view.snapshot("NSE", Response())
    live = snap["live"]
    t = live["trades"][0]
    assert t["exposure"] == "CLOSED" and t["valuation"] == "UNPRICED"
    assert t["realized"] is t["fees"] is t["sell"] is None and t["closed_ms"] == DUE
    assert not live["complete"] and live["reserved"] == 10002 and live["closed_unpriced"] == 1
    assert live["realized"] == 0 and live["floating"] == 0
    assert view.validated_replay(live, "NSE", model.info) is None
    desk.write(tmp_path/"NSE.json", dict(snap, live=dict(live,complete=True)))
    with pytest.raises(HTTPException):
        view.snapshot("NSE", Response())
    priced = dict(receipt, source_id="verified-2", sell=10100)
    assert desk.reconcile(tmp_path, model, priced, ledger.digest(priced), NEXT_T+300)
    assert not desk.reconcile(tmp_path, model, priced, ledger.digest(priced), NEXT_T+400)
    conflict = dict(priced, sell=9999)
    with pytest.raises(ValueError):
        desk.reconcile(tmp_path, model, conflict, ledger.digest(conflict), NEXT_T+500)
    book = desk.load_book(tmp_path, model, NEXT)
    assert len(book["carry"][0]["evidence"]) == 2
    desk.publish(tmp_path, model, book, "NORMAL_OPEN", {}, 0, NEXT_T+600, session=True)
    live = view.snapshot("NSE", Response())["live"]
    assert live["complete"] and not live["reserved"]
    assert live["realized"] == ledger.net("NSE", 10002, 10100)[0]
    assert path.read_bytes() == archive
    assert not desk.load_book(tmp_path, model, NEXT+timedelta(days=1))["carry"]


def test_mixed_positions_only_known_amounts_count(tmp_path):
    receipt = outage(tmp_path)
    model = candidate("NSE")
    book = desk.load_book(tmp_path, model, DAY)
    first = dict(book["trades"][0], symbol="TCS")
    ledger.close("NSE", first, DUE, 9950)
    book["trades"].insert(0, first)
    ledger.resolve(book, receipt, ledger.digest(receipt), NEXT_T)
    live = ledger.project(book, {}, NEXT_T)
    assert live["realized"] == first["realized"] < 0 and not live["complete"]
    assert view.Book.model_validate(live).reserved == 10002
    with pytest.raises(ValueError, match="Inconsistent paper totals"):
        view.Book.model_validate(dict(live, trades=live["trades"]*2, realized=live["realized"]*2,
                                      reserved=20004, closed_unpriced=2))


@pytest.mark.parametrize("damage", ["missing_state", "missing_carry", "altered_buy"])
def test_restart_requires_all_archived_reserves(tmp_path, damage):
    model = candidate("NSE")
    receipt = outage(tmp_path)
    desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    following = desk.load_book(tmp_path, model, NEXT)
    desk.publish(tmp_path, model, following, "CLOSED", {}, 0, NEXT_T+10)
    archive = tmp_path/f"NSE-{DAY}.json"
    original = archive.read_bytes()
    path = tmp_path/"NSE-state.json"
    book = desk.read(path)
    if damage == "missing_state":
        path.rename(tmp_path/"missing.json")
    else:
        if damage == "missing_carry":
            book["carry"] = []
        else:
            book["carry"][0]["buy"] = 1
        desk.write(path, book)
    with pytest.raises(ValueError):
        desk.load_book(tmp_path, model, NEXT)
    assert desk.read(path) == (None if damage == "missing_state" else book)
    assert archive.read_bytes() == original


def test_direct_priced_resolution_after_outage_cannot_be_replayed(tmp_path):
    receipt = dict(outage(tmp_path), sell=10050)
    model = candidate("NSE")
    assert desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    assert not desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T+500)
    assert not desk.load_book(tmp_path, model, NEXT)["carry"]
    assert desk.read(tmp_path/f"NSE-{DAY}.json")["trades"][0]["realized"] == ledger.net("NSE",10002,10050)[0]


def test_reconcile_refuses_active_writer_and_tampered_evidence(tmp_path):
    receipt = outage(tmp_path)
    path = tmp_path/"NSE-state.json"
    original = path.read_bytes()
    model = candidate("NSE")
    with closing(sqlite3.connect(tmp_path/"writer.sqlite3")) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    assert original == path.read_bytes()
    assert desk.reconcile(tmp_path, model, receipt, ledger.digest(receipt), NEXT_T)
    record = desk.read(path)
    record["trades"][0]["evidence"][0]["receipt"]["source_id"] = "altered"
    desk.write(path, record)
    with pytest.raises(ValueError, match="exit evidence"):
        desk.load_book(tmp_path, model, NEXT)
    assert not (tmp_path/f"NSE-{DAY}.json").exists()


def test_rollback_cannot_ignore_newer_or_conflicting_archive(tmp_path):
    model = candidate("NSE")
    state = tmp_path/"NSE-state.json"
    desk.write(state, ledger.empty(model, DAY))
    original = state.read_bytes()
    desk.write(tmp_path/f"NSE-{DAY}.json", dict(ledger.empty(model, DAY), blocked=1))
    with pytest.raises(ValueError, match="Conflicting paper archive"):
        desk.load_book(tmp_path, model, DAY)
    desk.write(tmp_path/f"NSE-{DAY}.json", ledger.empty(model, DAY))
    desk.write(tmp_path/f"NSE-{NEXT}.json", ledger.empty(model, NEXT))
    with pytest.raises(ValueError, match="newer"):
        desk.load_book(tmp_path, model, NEXT+timedelta(days=1))
    assert state.read_bytes() == original


def test_invalid_pending_decision_never_enters():
    for change in [dict(due=T+150), dict(expiry=T+60001), dict(at=T-1),
                   dict(symbol="TCS"), dict(score=float("inf"))]:
        book = signalled("NSE")
        book["decisions"]["30:INFY"].update(change)
        with pytest.raises(ValueError, match="pending"):
            ledger.validate(book)
        assert book["trades"] == []
    book = signalled("NSE")
    book["decisions"]["30:INFY"]["due"] = T+200
    ledger.advance(book, quote("NSE", T+200), T+200, market_open=True)
    assert book["trades"] == []


def test_restart_between_legacy_archive_and_rollover_keeps_both_files(tmp_path):
    model = candidate("NSE")
    outage(tmp_path)
    path = tmp_path/"NSE-state.json"
    old = desk.read(path)
    del old["schema"], old["carry"]
    ledger.close("NSE", old["trades"][0], DUE, 9930)
    archive = tmp_path/f"NSE-{DAY}.json"
    original = json.dumps(old, indent=2).encode()
    path.write_bytes(original)
    archive.write_bytes(original)
    for _ in range(2):
        following = desk.load_book(tmp_path, model, NEXT)
        assert following["day"] == str(NEXT) and not following["trades"] and not following["carry"]
        assert path.read_bytes() == archive.read_bytes() == original
    desk.write(archive, dict(old, blocked=old["blocked"]+1))
    with pytest.raises(ValueError, match="Conflicting paper archive"):
        desk.load_book(tmp_path, model, NEXT)
    assert path.read_bytes() == original


@pytest.mark.parametrize("damage", ["lost", "orphan", "duplicate", "wrong_due", "future_entry", "future_exit"])
def test_inconsistent_fills_never_roll_over(tmp_path, damage):
    outage(tmp_path)
    path = tmp_path/"NSE-state.json"
    book = desk.read(path)
    t = book["trades"][0]
    decision = book["decisions"]["30:INFY"]
    if damage == "lost":
        book["trades"] = []
    elif damage == "orphan":
        decision["state"] = "PASS"
    elif damage == "duplicate":
        book["decisions"]["duplicate"] = decision
    elif damage == "wrong_due":
        decision["due"] += 1
    elif damage == "future_entry":
        book["updated_ms"] = t["opened_ms"]-1
    else:
        ledger.close("NSE", t, DUE, 9900)
        book["updated_ms"] = DUE-1
    desk.write(path, book)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        desk.load_book(tmp_path, candidate("NSE"), NEXT)
    assert path.read_bytes() == before and not (tmp_path/f"NSE-{DAY}.json").exists()


def test_unambiguous_legacy_only_and_archive_collision(tmp_path):
    model = candidate("NSE")
    outage(tmp_path)
    path = tmp_path/"NSE-state.json"
    old = desk.read(path)
    del old["schema"], old["carry"]
    desk.write(path, old)
    assert desk.load_book(tmp_path, model, NEXT)["day"] == str(DAY)
    old["trades"][0]["closed_ms"] = DUE
    desk.write(path, old)
    with pytest.raises(ValueError):
        desk.load_book(tmp_path, model, NEXT)
    ledger.close("NSE", old["trades"][0], DUE, 9930)
    desk.write(path, old)
    archive = tmp_path/f"NSE-{DAY}.json"
    desk.write(archive, {"conflict": True})
    with pytest.raises(ValueError):
        desk.load_book(tmp_path, model, NEXT)
    assert desk.read(archive) == {"conflict": True}


@pytest.mark.parametrize("failure", ["projection", "publication"])
def test_publication_failure_does_not_interrupt_exits(tmp_path, monkeypatch, failure):
    model = candidate("NSE")
    book = signalled("NSE")
    write = desk.write

    def fail(*args):
        raise OSError("denied")

    if failure == "projection":
        monkeypatch.setattr(ledger, "project", fail)
    else:
        monkeypatch.setattr(desk, "write", lambda path,data: fail() if path.name=="NSE.json" else write(path,data))
    for at in (T+500, DUE):
        desk.publish(tmp_path, model, book, "NORMAL_OPEN", quote("NSE", at), 10, at, session=True)
        book = desk.load_book(tmp_path, model, DAY)
    assert book["trades"][0]["closed_ms"] == DUE
    monkeypatch.setattr(desk, "write", fail)
    before = desk.load_book(tmp_path, model, DAY)
    with pytest.raises(OSError):
        desk.publish(tmp_path, model, book, "NORMAL_OPEN", {}, 0, DUE+200, session=True)
    assert book == before


def test_one_open_share_blocks_other_pending_listings():
    book = signalled("NSE")
    book["decisions"]["30:TCS"] = dict(book["decisions"]["30:INFY"], symbol="TCS")
    q = quote("NSE", T+500)
    q["TCS"] = dict(q["INFY"], symbol="TCS")
    ledger.advance(book, q, T+500, market_open=True)
    assert len(book["trades"]) == 1 and book["blocked"] == 1 and ledger.reserved(book)==10002
