"""Direct MT5 recorder and both paper families, using only a disposable database."""
import asyncio
import json
from copy import deepcopy

import pytest
from test_paper_runtime import isolated, prepare  # noqa: F401

from research_backend.app import paper_desk, paper_ledger, recording_source, tick_history
from research_backend.app.markets import providers, rolling, stream_plan, stream_sources, stream_store, stream_ticks
from research_backend.app.markets.contracts import digest
from scripts import ai_comparison as cmp
from scripts.paper_example import Example


def test_native_adapter_recovers_worker_error_but_rejects_changed_terminal(monkeypatch):
    sim = Example(cmp.LOCAL)
    monkeypatch.setattr(providers, "now", lambda: sim.now)
    sim.setup()
    plan = stream_plan.current()
    group, = plan["groups"]
    _, items, interval = stream_plan.inspect(plan, group)
    stream = group["stream_id"]
    observer = rolling.Observer()
    terminal = next(k for k in tick_history.SESSION_ZONES if k.startswith("mt5-"))
    source = digest(["MT5", terminal])
    reads = []

    async def read(items, start, end, feed, expected, *, after_wait):
        reads.append(expected)
        if len(reads) == 2:
            raise OSError("simulated feed interruption")
        if len(reads) == 3:
            assert observer.states[stream] == "SOURCE_UNAVAILABLE"
        if len(reads) == 4:
            assert observer.states[stream] == "OBSERVING"
            raise recording_source.FeedChanged
        assert len(reads) <= 4
        return terminal, [tick_history.Tick(i["provider_symbol"], end-1, end-1+7200000, end,
                                            0, 1.11234, 1.11245, 0., 7, 7., 6) for i in items]

    async def advance(seconds):
        sim.now += int(seconds*1000)

    sim.now += 1000
    monkeypatch.setattr(stream_ticks, "read", read)
    monkeypatch.setattr(rolling.asyncio, "sleep", advance)
    with pytest.raises(stream_sources.SourceError, match="BINDING_CHANGED"):
        asyncio.run(observer._observe(plan, group, items, interval))
    assert reads == [None, source, source, source]
    state = stream_store.audit(stream)
    assert state["source_id"] == source and state["generation"] == 1
    assert not state["active"] and state["gaps"] == 8 and state["seq"] == 16


def test_four_pair_outage_protects_both_families(monkeypatch, tmp_path, record_property):
    sim = prepare(monkeypatch, cmp.LOCAL)
    primary = paper_ledger.audit(paper_desk.FX)
    plan = stream_plan.current()
    group, = plan["groups"]
    stream = group["stream_id"]
    _, items, interval = stream_plan.inspect(plan, group)
    stream_store.release(stream, *sim.owners[stream])
    observer = rolling.Observer()
    sessions = [cmp.start(sim.now, "synthetic", tmp_path/name/"2026-02-04"/"book.json", overnight=v3)
                for name, v3 in (("original", False), ("overnight", True))]
    books = [b for session, _ in sessions for b in session["books"].values()]
    assert len(books) == 18
    limits = [deepcopy(b["state"]["account"]) for b in books]
    trace = []
    calls = []

    def sample(label):
        state = stream_store.status(stream)
        assert state["active"] and observer.owners[stream] == (state["owner"], state["generation"])
        assert [b["state"]["account"] for b in books] == limits
        positions = [p for b in books for p in b["state"]["positions"].values()]
        trace.append(dict(stage=label, generation=state["generation"], cursor=state["cursor"],
                          gaps=state["gaps"], opened=len(positions),
                          unpriced=sum(p["unpriced"] for p in positions),
                          pending=sum(len(b["state"]["pending"]) for b in books),
                          closed=sum(len(b["state"]["episodes"]) for b in books)))

    def step(stop=False):
        for session, config in sessions:
            assert not session["order_authority"] and session["diagnostic_only"]
            cmp.tick(session, config, stop=stop, protect_only=stop)

    def packet(stamp):
        return sim.now, [dict(identity=sim.ids[name], observed_ms=stamp, received_ms=sim.now,
                              source_id="a"*64, ordinal=0, bid=bid, ask=bid+5, kind="QUOTE")
                         for name, bid in sim.prices.items()]

    async def feed(items, cursor, started, *, expected_source, before_read):
        await before_read()
        assert expected_source == "a"*64
        calls.append(cursor)
        if len(calls) == 1:
            for index in range(3):
                sim.now += 500
                yield packet(sim.now)
                step()
                if index == 0:
                    # Both A books open four, V3 J admits two, and E approves two.
                    for review in list(sessions[0][0]["reviews"].values())[:2]:
                        review["gemma"] = dict(verdict="PASS", reason="ALIGNED",
                                               finished_ms=sim.now+1, latency_ms=1)
            sample("Before outage")
            assert [len(b["state"]["positions"]) for b in books] == [
                4, 0, 0, 0, 2, 0, 4, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0]
            assert trace[-1]["opened"] == 12 and not trace[-1]["pending"]
            raise stream_sources.SourceError("SOURCE_UNAVAILABLE")
        assert len(calls) == 2 and cursor == trace[0]["cursor"]
        step(stop=True)
        sample("Feed unavailable")
        assert trace[-1]["unpriced"] == 12 and not trace[-1]["closed"]
        assert all(s["status"] == "DRAINING" for s, _ in sessions)
        for index, (session, cfg) in enumerate(sessions):
            path = tmp_path / str(index) / "book.json"
            cmp.save(path, session)
            sessions[index] = (cmp._checkpoint(path), cfg)
        books[:] = [b for session, _ in sessions for b in session["books"].values()]
        lost = sim.now
        sim.now += 500
        yield packet(lost-1)
        step()
        sample("History replay")
        assert trace[-1]["opened"] == 12 and not trace[-1]["closed"]
        sim.now += 500
        yield packet(sim.now)
        step()
        sample("Fresh executable quotes")
        assert all(s["status"] == "STOPPED" and not cmp._exposed(s) for s, _ in sessions)
        assert trace[-1]["closed"] == 12
        assert all(e["closed_ms"] == sim.now for b in books for e in b["state"]["episodes"])
        # End the test only after the recorder has committed the fresh packet.
        complete.set()
        await asyncio.Future()

    async def run():
        task = asyncio.create_task(observer._observe(plan, group, items, interval))
        done = asyncio.create_task(complete.wait())
        try:
            finished, _ = await asyncio.wait([task, done], timeout=20, return_when=asyncio.FIRST_COMPLETED)
            if task in finished:
                await task
            assert complete.is_set()
        finally:
            task.cancel()
            done.cancel()
            await asyncio.gather(task, done, return_exceptions=True)

    complete = asyncio.Event()
    monkeypatch.setattr(stream_sources, "batches", feed)
    asyncio.run(run())
    assert not observer.owners
    audited = stream_store.audit(stream)
    assert not audited["active"] and audited["gaps"] == 4
    assert paper_ledger.audit(paper_desk.FX) == primary
    assert all(not b["state"]["unsettled"] for b in books)
    assert sum(a["result"]["status"] == "OPEN" for b in books for a in b["actions"]) == 12
    record_property("fx_outage", json.dumps(dict(books=len(books), trace=trace)))
