"""Synthetic mixed-provider recordings. Never open a real terminal or transport."""
import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from research_backend.app import db, paper_ledger as ledger, quote_recording
from research_backend.app.markets.eligibility import Quote
from research_backend.app.markets import acquisition, calendar, capture, instrument_registry as registry
from research_backend.app.markets import providers, rolling, stream_plan as plans, stream_sources, stream_store

DAY = "2026-02-03"
NOW = int(datetime(2026,2,3,5,tzinfo=UTC).timestamp()*1000)
ISIN = "INE000A01001"


@pytest.fixture
def sim(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"quotes.sqlite3")
    db.initialize()
    s = SimpleNamespace(now=NOW)
    for attr in ("env","client","read"):
        monkeypatch.setattr(providers,attr,lambda *args:pytest.fail("Unexpected provider access"))
    monkeypatch.setattr(providers,"now",lambda:s.now)
    monkeypatch.setattr(stream_sources,"batches",lambda *a,**k:pytest.fail("Unexpected live stream"))
    yield s
    assert not db.rows("SELECT * FROM market_ticket")


def fx(symbol):
    return dict(venue="FX",symbol=symbol,provider="MT5",provider_symbol=symbol+".demo",
                tick_size=1,lot_size=100000,quantity_step=1000,settlement="FX_SPOT",
                permitted_use="PAPER",order_types=["MARKET"],publication_delay_ms=0,fx_schedule="NEW_YORK_17")


def cash(venue):
    return dict(venue=venue,symbol="TEST",isin=ISIN,provider="UPSTOX",provider_symbol=venue+"_EQ|"+ISIN,
                tick_size=5,lot_size=1,quantity_step=1,settlement="CASH_T1",permitted_use="PAPER",
                order_types=["MARKET"],publication_delay_ms=0)


def registration(mixed):
    if not mixed:
        return registry.register(registry.Registration(day=DAY,instruments=[fx(p) for p in registry.BASELINE]))
    calendar.save(calendar.Override(venue="BSE",day=DAY,closed=False,reference="synthetic"))
    listing = acquisition.register(acquisition.Register(listings=[
        dict(venue=v,symbol="TEST",isin=ISIN,start=DAY,source="https://example.org/demo") for v in ("NSE","BSE")]))
    return registry.register(registry.Registration(day=DAY,listings_id=listing["id"],
        instruments=[fx("EURUSD"),fx("GBPUSD"),cash("NSE"),cash("BSE")]))


def start(receipt):
    return plans.Change(action="START",registry_id=receipt["id"],consent=True,revision=plans.current()["revision"])


def observation(item,stamp,ordinal):
    return dict(identity=item["identity"],observed_ms=stamp,received_ms=stamp,ordinal=ordinal,
                bid=100000,ask=100005,kind="QUOTE",source_id="a"*64)


def book(item,stamp,bid=99999,ask=100000):
    return Quote(**{k:item[k] for k in ("identity","mapping_version","provider","provider_symbol")},
                 observed_ms=stamp,received_ms=stamp,bid=bid,ask=ask,transport="CONNECTED")


def open_with_pending(saved,sim):
    ledger.create(ledger.Account(portfolio="stream",currency="USD",capital=500000,risk_limit=10000))
    first,second=saved["instruments"][:2]
    orders=[ledger.reserve("stream",item["symbol"],ledger.Proposal(
        registry_id=saved["id"],quote=book(item,sim.now),side="BUY",quantity=1000,stop=99000,
        target=102000,fee_per_side=10,slippage=0,expires_ms=sim.now+60000)) for item in (first,second)]
    sim.now+=1
    fill=ledger.Fill(reservation=orders[0]["reservation"],action="ENTRY",fill_id="open",
                     quote=book(first,sim.now),quantity=1000,price=100000,fee=10)
    assert ledger.fill("stream","fill",fill)["status"]=="OPEN"
    state=ledger.audit("stream")
    assert len(state["positions"])==len(state["pending"])==1
    return state, fill.reservation


async def wait_for(predicate):
    async with asyncio.timeout(8):
        while not predicate():
            await asyncio.sleep(0.02)


def test_mt5_transient_reads_keep_fenced_cursor_and_source(sim, monkeypatch):
    plan = plans.change(start(registration(False)))
    group, = plan["groups"]
    key = group["stream_id"]
    _, items, interval = plans.inspect(plan, group)
    observer = rolling.Observer()
    seen = []
    failures = [TimeoutError(), stream_sources.SourceError("SOURCE_UNAVAILABLE"),
                stream_sources.SourceError("RATE_LIMITED"), None] + [TimeoutError() for _ in range(10)]

    async def feed(items, cursor, start, *, expected_source, before_read):
        await before_read()
        seen.append((cursor, expected_source, observer.owners[key]))
        sim.now += 100
        if not cursor or not failures:
            yield sim.now, [observation(i, sim.now, 0) for i in items]
        if failures:
            error = failures.pop(0)
            if error:
                raise error
            return  # An unexpected EOF is a timeout too.
        raise stream_sources.SourceError("BINDING_CHANGED")

    async def pause(seconds):
        delays.append(seconds)
        sim.now += seconds * 1000

    delays = []
    monkeypatch.setattr(stream_sources, "batches", feed)
    monkeypatch.setattr(rolling.asyncio, "sleep", pause)
    with pytest.raises(stream_sources.SourceError, match="BINDING_CHANGED"):
        asyncio.run(observer._observe(plan, group, items, interval))
    assert delays == [1, 2, 4, 8] + [10]*10
    assert seen == [(0, None, seen[0][2])] + [(NOW+100, "a"*64, seen[0][2])]*len(delays)
    state = stream_store.audit(key)
    assert state["generation"] == 1 and state["cursor"] == sim.now
    assert state["gaps"] == (len(delays)+1)*len(items) and not observer.owners
    assert not stream_store.status(key)["active"]


@pytest.mark.parametrize("fault", ["stop", "replaced", "cancel", "append", "cutoff"])
def test_mt5_recovery_respects_fences_and_never_replays_writes(sim, monkeypatch, fault):
    plan = plans.change(start(registration(False)))
    group, = plan["groups"]
    key = group["stream_id"]
    _, items, interval = plans.inspect(plan, group)
    if fault == "cutoff":
        sim.now = interval[2] - 500
    observer = rolling.Observer()
    reads = []

    async def feed(items, cursor, start, *, expected_source, before_read):
        await before_read()
        reads.append(cursor)
        if fault == "append":
            sim.now += 1
            yield sim.now, [observation(i, sim.now, 0) for i in items]
        raise stream_sources.SourceError("SOURCE_UNAVAILABLE")

    async def interrupt(seconds):
        assert observer.states[key] == "SOURCE_UNAVAILABLE"
        if fault == "stop":
            plans.change(plans.Change(action="STOP", revision=plan["revision"]))
        elif fault == "replaced":
            sim.now += stream_store.LEASE_MS+1
            stream_store.claim(key, "b"*32)
        elif fault == "cancel":
            raise asyncio.CancelledError
        elif fault == "cutoff":
            assert seconds == 0.5
            sim.now = interval[2]
        else:
            pytest.fail("Must not retry an ambiguous commit")

    if fault == "append":
        append = stream_store.append

        def lost_ack(*args, **kwargs):
            append(*args, **kwargs)
            raise TimeoutError("Lost acknowledgement")

        monkeypatch.setattr(stream_store, "append", lost_ack)
    monkeypatch.setattr(stream_sources, "batches", feed)
    monkeypatch.setattr(rolling.asyncio, "sleep", interrupt)
    expected = {"cancel": asyncio.CancelledError, "append": TimeoutError}.get(fault, HTTPException)
    if fault == "cutoff":
        asyncio.run(observer._observe(plan, group, items, interval))
    else:
        with pytest.raises(expected):
            asyncio.run(observer._observe(plan, group, items, interval))
    assert reads == [0] and not observer.owners
    state = stream_store.audit(key)
    assert state["batches"] == 1
    assert state["cursor"] == (sim.now if fault == "append" else 0)
    assert state["active"] == (fault == "replaced")
    if state["active"]:
        assert state["owner"] == "b"*32


@pytest.mark.parametrize("mixed",[False,True])
def test_four_symbols_three_rotations_resume_and_offline_peer(sim,monkeypatch,mixed):
    saved = registration(mixed)
    account,reservation=open_with_pending(saved,sim)
    sim.now += 1
    reference = {}
    seen = []

    async def synthetic(items,cursor,started_ms,*,expected_source,before_read):
        await before_read()
        venue = items[0]["venue"]
        seen.append((venue,cursor,expected_source))
        if venue == "BSE":
            raise stream_sources.SourceError("LOGIN_REQUIRED")
        for i in range(4):
            stamp = started_ms+10*(i+1)
            if stamp > sim.now:
                break
            rows = [observation(item,stamp,n) for item in items for n in (0,1)]
            if cursor >= stamp:
                continue
            if cursor:
                # Restart overlap has a new receipt time for a previous occurrence.
                prior = dict(observation(items[0],cursor,0),received_ms=stamp)
                rows.insert(0,prior)
            reference.setdefault(venue,[]).extend(r for r in rows if r["observed_ms"]==stamp)
            yield stamp,rows
        await asyncio.Event().wait()

    monkeypatch.setattr(stream_sources,"batches",synthetic)

    async def scenario():
        first = rolling.Observer(max_rows=2)
        req = start(saved)
        # Freeze the approved plan before letting the synthetic readers progress.
        plan = plans.change(req)
        sim.now += 20
        streams = {g["venue"]:g["stream_id"] for g in plan["groups"]}
        assert sum(len(g["members"]) for g in plan["groups"]) == 4
        await first.resume()
        try:
            await wait_for(lambda: all(first.states.get(k)==("LOGIN_REQUIRED" if v=="BSE" else "OBSERVING")
                                       for v,k in streams.items()))
            await wait_for(lambda: all(g["cursor"]==sim.now for g in first.snapshot()["groups"] if g["venue"]!="BSE"))
        finally:
            await first.shutdown()
        assert plans.current()==plan
        second = rolling.Observer(max_rows=2)
        previous = sim.now
        sim.now += 20
        await second.resume()
        try:
            await wait_for(lambda: all(second.states.get(k)==("LOGIN_REQUIRED" if v=="BSE" else "OBSERVING")
                                       for v,k in streams.items()))
            await wait_for(lambda: all(g["cursor"]==sim.now for g in second.snapshot()["groups"] if g["venue"]!="BSE"))
            assert ("FX",previous,"a"*64) in seen
            with pytest.raises(HTTPException):
                await second.change(req)
            stopped = await second.change(plans.Change(action="STOP",revision=plan["revision"]))
            assert not stopped["enabled"]
        finally:
            await second.shutdown()
        for venue,key in streams.items():
            rows = stream_store.replay(key)
            state = stream_store.status(key)
            assert not state["active"] and state["generation"] >= 2
            if venue=="BSE":
                assert rows and all(r["kind"]=="GAP" and r["reason"]=="LOGIN_REQUIRED" for r in rows)
                assert not state["watermarks"]
                continue
            assert state["segments"] >= 4
            assert [r["seq"] for r in rows]==list(range(1,len(rows)+1))
            assert [{k:v for k,v in row.items() if k not in ("seq","late")} for row in rows]==reference[venue]
            assert all("source_id" not in r for r in rolling.replay(key,0,3)["events"])
            assert stream_store.replay(key,after=3)==rows[3:]
            from research_backend.app.markets import desk
            kind = "STREAM_V1/block/" + key
            with pytest.raises(HTTPException,match="unavailable"):
                desk.reports(kind)
            with pytest.raises(HTTPException,match="unavailable"):
                desk.report(state["head"])
        from research_backend.app import event_store
        timeline=event_store.page(limit=100)["items"]
        boundaries=sum(stream_store.status(k)["segments"]-1 for k in streams.values())
        assert sum(e["stage"]=="SEGMENT_ROTATED" for e in timeline)==boundaries
        assert ledger.audit("stream")==account
        item=saved["instruments"][0]
        last=next(r for r in reversed(stream_store.replay(streams["FX"])) if r["identity"]==item["identity"])
        exit_fill=ledger.Fill(reservation=reservation,action="EXIT",fill_id="final",quantity=1000,
            quote=book(item,last["observed_ms"],last["bid"],last["ask"]),price=last["bid"],fee=10)
        first_close=ledger.fill("stream","exit",exit_fill)
        assert first_close["episode_net"]==-20
        assert ledger.fill("stream","retry",exit_fill)==first_close
        end=ledger.audit("stream")
        assert len(end["episodes"])==len(end["pending"])==1 and end["cash"]==499980
        exits=[e for e in event_store.page(limit=100)["items"] if e["stage"]=="CLOSED"]
        assert len(exits)==1 and exits[0]["key"]==first_close["receipt"]
    asyncio.run(scenario())


def test_unconfirmed_settings_and_replaced_plan_never_admit_a_writer(sim):
    saved = registration(True)
    with pytest.raises(ValueError):
        plans.Change(action="START",registry_id=saved["id"],revision="0"*64)
    plan = plans.change(start(saved))
    with pytest.raises(HTTPException,match="rolling"):
        quote_recording.claim(quote_recording.RecordingConfig(symbols=["EURUSD"]))
    with pytest.raises(HTTPException,match="rolling"):
        capture.claim(capture.Capture(venue="NSE",symbols=["TEST"],source="UPSTOX",isins={"TEST":ISIN},minutes=5))
    group = plan["groups"][0]
    state,items,interval = plans.inspect(plan,group)
    assert state=="OPEN"
    lease=(group["stream_id"],"a"*32)
    gen=stream_store.claim(*lease)["generation"]
    plans.change(plans.Change(action="STOP",revision=plan["revision"]))
    with pytest.raises(HTTPException,match="authorized"):
        stream_store.append(*lease,gen,expected_cursor=0,cursor=NOW,rows=[observation(items[0],NOW,0)],
            guard=lambda conn:rolling._guard(conn,plan=plan,group=group,interval=interval))
    assert stream_store.status(lease[0])["seq"]==0


def test_follow_only_unchanged_dated_identity(sim):
    plan = plans.change(start(registration(False)))
    group = plan["groups"][0]
    sim.now += 86_400_000
    assert plans.inspect(plan,group)[0]=="REGISTRY_REQUIRED"
    items=[fx(p) for p in registry.BASELINE]
    next_day=registry.register(registry.Registration(day="2026-02-04",instruments=items))
    assert plans.inspect(plan,group)[0]=="OPEN"
    items[0]["provider_symbol"]="EURUSD.changed"
    registry.register(registry.Registration(day="2026-02-04",instruments=items,expected_id=next_day["id"]))
    assert plans.inspect(plan,group)[0]=="MAPPING_CHANGED"


def test_opt_in_later_day_checks_hours_but_never_creates_a_trading_registry(sim):
    plan = plans.change(start(registration(True)).model_copy(update=dict(follow_dates=True)))
    groups = {g["venue"]:g for g in plan["groups"]}
    sim.now += 86_400_000
    assert plans.inspect(plan,groups["FX"])[0]=="OPEN"
    assert plans.inspect(plan,groups["BSE"])[0]=="UNKNOWN_CALENDAR"
    with db.transaction() as conn:
        assert registry.current_id(conn,"2026-02-04") is None
    calendar.save(calendar.Override(venue="BSE",day="2026-02-04",closed=False,reference="synthetic"))
    assert plans.inspect(plan,groups["BSE"])[0]=="OPEN"
    changed = [fx(p) for p in registry.BASELINE]
    changed[0]["provider_symbol"]="EURUSD.replaced"
    registry.register(registry.Registration(day="2026-02-04",instruments=changed))
    sim.now += 86_400_000
    assert plans.inspect(plan,groups["FX"])[0]=="MAPPING_CHANGED"
    assert plans.inspect(plan,groups["BSE"])[0]=="MAPPING_CHANGED"


def test_cloned_profile_and_reverted_start_pointer_cannot_reopen_source(sim,monkeypatch):
    plan = plans.change(start(registration(False)))
    group = plan["groups"][0]
    monkeypatch.setattr(plans,"_profile",lambda:"other")
    assert plans.inspect(plan,group)[0]=="RECONFIRM_PROFILE"
    assert "profile" not in rolling.Observer().snapshot()
    with db.transaction() as conn:
        old = conn.execute("SELECT payload FROM desk_policy WHERE key=?",(plans.KEY,)).fetchone()[0]
    plans.change(plans.Change(action="STOP",revision=plan["revision"]))
    with db.transaction() as conn:
        conn.execute("UPDATE desk_policy SET payload=? WHERE key=?",(old,plans.KEY))
    with pytest.raises(HTTPException,match="integrity"):
        plans.current()
    observer = rolling.Observer()
    asyncio.run(observer.resume())
    assert not observer.tasks
    with db.transaction() as conn:
        conn.execute("DELETE FROM desk_policy WHERE key=?",(plans.KEY,))
    with pytest.raises(HTTPException,match="integrity"):
        plans.current()
