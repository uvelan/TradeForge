"""Compare controlled whole-second reads against independently enumerated identities."""
import asyncio
import pytest

from test_tick_recording import FEED, NOW, OFFSET, URL, bridge, db, mt, raw, rec, store

SYMBOLS = [f"FX{i}" for i in range(8)]
START = NOW//1000*1000


def recovery(monkeypatch, duration, symbols=SYMBOLS):
    monkeypatch.setattr(rec, "now_ms", lambda: START-1)
    root = rec.claim(rec.RecordingConfig(symbols=symbols, mode="TICKS"))
    monkeypatch.setattr(store, "time_ns", lambda: (START+1)*1_000_000)
    assert store.commit(store.next_window(root, START), FEED, [])
    monkeypatch.setattr(rec, "now_ms", lambda: START+duration)
    rec.finish(root, "STOPPED")
    monkeypatch.setattr(store, "time_ns", lambda: (START+duration)*1_000_000)
    monkeypatch.setattr(store.CaptureClock, "sample", lambda self: (START+duration, 0))
    return rec.claim(None, root)


@pytest.mark.parametrize("duration", [30000, 61000])
def test_dense_recovery_oracle(client, monkeypatch, duration):
    key = recovery(monkeypatch, duration)
    adapter = bridge(monkeypatch, [])
    bounds = []

    def copy(symbol, left, right, flags):
        a,b = [int(t.timestamp())*1000-OFFSET for t in (left,right)]
        if symbol == SYMBOLS[0]:
            bounds.append((a-START,b-START))
        return [raw(t) for t in range(a,b+1,4)]

    adapter.copy_ticks_range = copy
    asyncio.run(store.run(key, 1))
    result = rec.detail(key)
    print(result["state"], result["reason"], result["samples"], bounds)
    assert result["state"] == "COMPLETE"
    assert len(set(bounds)) == len(bounds)
    assert result["ticks"]["cursor_ms"] == START+duration
    assert result["ticks"]["retries"] == 0
    with db.transaction() as conn:
        rows = conn.execute("SELECT sequence,market_utc_ms,symbol,ordinal FROM recorded_ticks "
                            "WHERE recording_id=? ORDER BY sequence", (key,))
        for i, row in enumerate(rows):
            assert tuple(row) == (i+1, START+(i//8)*4, SYMBOLS[i%8], 0)
        assert i+1 == duration*2
    windows = client.get(URL+"/"+key+"/windows").json()["items"]
    assert windows[0]["subdivisions"] > 0
    assert all(w["status"]=="READ" for w in windows)
    assert sum(w["added"] for w in windows)==duration*2


@pytest.mark.parametrize("count", [50000, 50001])
def test_raw_capacity_before_boundary_filter(client, monkeypatch, count):
    key = recovery(monkeypatch, 321, ["EURUSD"])
    # Whole-second rounding returns rows after the exclusive cutoff too.
    bridge(monkeypatch, [raw(START), raw(START+321)] + [raw(START+999)]*(count-2))
    asyncio.run(store.run(key, 1))
    info = rec.detail(key)
    audit, = client.get(URL+"/"+key+"/windows").json()["items"]
    assert audit["returned_rows"] == count
    assert info["ticks"]["retries"] == 0
    if count == 50000:
        assert info["state"] == "COMPLETE" and info["samples"] == 1
        assert audit["remaining_ms"] == 0
    else:
        assert info["reason"] == "SOURCE_CAPACITY" and info["samples"] == 0
        assert audit["remaining_ms"] == 321
        assert info["ticks"]["cursor_ms"] == START


@pytest.mark.parametrize("fault", ["revised", "overlap", "empty", "outage", "normal"])
def test_subdivision_reconciles_ties_and_preserves_failures(client, monkeypatch, fault):
    key = recovery(monkeypatch, 4000, ["EURUSD"])
    adapter = bridge(monkeypatch, [])
    attempts = []
    split = START+2000
    # Force a split with right-boundary rows. An accepted overlap replays
    # both equal and different occurrences exactly at the split.
    first = [] if fault=="empty" else [raw(START), raw(split-1)]
    second = [raw(split), raw(split), raw(split, bid=1.11), raw(split+1999), raw(split+2000)]

    def copy(symbol, left, right, flags):
        end = int(right.timestamp())*1000-OFFSET
        attempts.append(end)
        if len(attempts)==1 or (fault=="overlap" and len(attempts)>2):
            return [raw(START)]*50001
        if len(attempts)==2:
            return first + second[:3]
        if fault=="revised":
            return first[1:]+second
        if fault=="outage" and len(attempts)==3:
            return None
        return first+second

    adapter.copy_ticks_range = copy
    asyncio.run(store.run(key, .01))
    data = rec.detail(key)
    audit = client.get(URL+"/"+key+"/windows").json()["items"]
    assert audit[0]["requested_until_ms"]==START+4000
    assert audit[0]["until_ms"]==split and audit[0]["rejected_rows"]==50001
    assert audit[0]["subdivisions"]==1 and audit[0]["remaining_ms"]==2000
    if fault in ("revised", "overlap"):
        assert data["reason"]==("HISTORY_CHANGED" if fault=="revised" else "SOURCE_CAPACITY")
        assert data["ticks"]["cursor_ms"]==split and data["samples"]==2
        if fault=="overlap":
            assert attempts[-1]==split+1000
        return
    assert data["state"]=="COMPLETE"
    if fault=="empty":
        assert audit[0]["empty_symbols"]==["EURUSD"]
    if fault=="outage":
        assert [w["status"] for w in audit]==["READ","SOURCE_UNAVAILABLE","RECOVERED"]
        assert data["ticks"]["recovered_windows"]==1
    rows = client.get(URL+"/"+key+"/ticks").json()["items"]
    assert [(r["market_utc_ms"], r["ordinal"], r["bid"]) for r in rows] == (
        ([(START,0,1.12),(split-1,0,1.12)] if first else []) +
        [(split,0,1.12),(split,1,1.12),(split,2,1.11),(split+1999,0,1.12)])


def test_cancel_during_subdivision(client, monkeypatch):
    key = recovery(monkeypatch, 30000)
    calls = []

    async def exercise():
        pending = asyncio.Event()

        async def request(owner, mode, symbols, start, end, feed):
            calls.append(end)
            if len(calls)==1:
                raise mt.RequestLimit(50001)
            pending.set()
            await asyncio.Future()

        monkeypatch.setattr(store.recording_worker, "request", request)
        task = asyncio.create_task(store.run(key, 1))
        await asyncio.wait_for(pending.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        rec.finish(key, "STOPPED")

    asyncio.run(exercise())
    assert calls==[START+30000, START+15000]
    assert rec.detail(key)["ticks"]["cursor_ms"]==START
    assert rec.detail(key)["ticks"]["attempts"]==0


def test_chained_partial_recovery_and_late_tick(client, monkeypatch):
    from test_tick_recording import event
    key = recovery(monkeypatch, 60000, ["EURUSD"])
    for offset in (0, 1000):
        w = store.next_window(key, START+60000)
        sub = store.smaller(w, 50001)
        assert store.commit(sub, FEED, [event(w.cursor+offset)])
        rec.finish(key, "INTERRUPTED", "SHUTDOWN")
        original = client.get(URL+"/"+key+"/download").content
        db.initialize()
        child = rec.claim(None, key)
        assert rec.detail(child)["ticks"]["from_ms"] == sub.end
        assert rec.detail(child)["ticks"]["until_ms"] == START+60000
        assert client.get(URL+"/"+key+"/download").content == original
        key = child
    w = store.next_window(key, START+60000)
    assert store.commit(store.smaller(w, 50001), FEED, [])
    last = store.next_window(key, START+60000)
    assert not store.commit(last, FEED, [event(last.cursor-1),event(last.cursor)])
    assert rec.detail(key)["state"]=="COMPLETE"
    assert client.get(URL+"/"+key+"/windows").json()["items"][-1]["late_count"]==1


@pytest.mark.parametrize("bad", [dict(bid=float("inf")),dict(volume=2**63),dict(flags=-1),
                                  dict(volume_real=-1.),dict(ask=float("nan")),dict(time_msc=2**63)])
def test_invalid_values_are_rejected(monkeypatch, bad):
    bridge(monkeypatch,[raw(START, **bad)])
    with pytest.raises(mt.TickIntegrityError, match="INVALID_TICK"):
        mt.read_ticks(["EURUSD"], START, START+1, FEED)


def test_missing_field(monkeypatch):
    bridge(monkeypatch,[dict(time_msc=START+OFFSET)])
    with pytest.raises(mt.TickIntegrityError, match="INVALID_TICK"):
        mt.read_ticks(["EURUSD"], START, START+1, FEED)
