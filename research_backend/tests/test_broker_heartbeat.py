from datetime import UTC, datetime
import time
from types import SimpleNamespace

import pytest

from research_backend.app import broker_heartbeat as hb


NOW = int(datetime(2026, 6, 12, 7, 48, tzinfo=UTC).timestamp()*1000)


class Terminal:
    connected = True
    server = "MetaQuotes-Demo"

    def initialize(self, **kwargs):
        return True

    def terminal_info(self):
        return SimpleNamespace(connected=self.connected)

    def account_info(self):
        return SimpleNamespace(server=self.server, login=123456)

    def symbol_info_tick(self, symbol):
        if symbol == "GBPUSD":
            return None
        return SimpleNamespace(time_msc=NOW+3*3600000, bid=0.70254, ask=0.70256)


def test_heartbeat_and_price_clocks_are_independent(monkeypatch):
    monkeypatch.setattr(hb,"now_ms",lambda: NOW+4000)
    data = hb.read_terminal(Terminal(),["AUDUSD","GBPUSD"])
    aud = data["AUDUSD"]
    assert aud["quote_ms"] == NOW
    assert hb.describe(aud,NOW+5000)["freshness"] == "FRESH"
    later = hb.describe(aud,NOW+5001)
    assert (later["connection"],later["freshness"]) == ("CONNECTED","STALE")
    assert hb.describe(data["GBPUSD"],NOW+5001)["freshness"] == "UNKNOWN"
    assert data["GBPUSD"]["connection"] == "CONNECTED"
    assert "123456" not in str(data)
    for t in [NOW, NOW+4000+hb.MAX_SAMPLE_AGE_MS+1]:
        expired = hb.describe(aud,t)
        assert expired["connection"] == expired["freshness"] == "UNKNOWN"


def test_feed_changes_and_unknown_clocks_are_not_trusted(monkeypatch):
    monkeypatch.setattr(hb,"now_ms",lambda: NOW)
    terminal = Terminal()
    terminal.server = "Other"
    sample = hb.read_terminal(terminal,["AUDUSD"])["AUDUSD"]
    assert sample["connection"] == "CONNECTED" and sample["quote_ms"] is None
    terminal.server = "MetaQuotes-Demo"
    servers = iter(["MetaQuotes-Demo","Other"])
    terminal.account_info = lambda: SimpleNamespace(server=next(servers))
    sample = hb.read_terminal(terminal,["AUDUSD"])["AUDUSD"]
    assert sample["connection"] == "UNKNOWN" and sample["quote_ms"] is None


@pytest.mark.parametrize("flag,expected",[(False,"DISCONNECTED"),(None,"UNKNOWN")])
def test_no_tick_probe_on_disconnection(flag,expected):
    terminal = Terminal()
    terminal.connected = flag
    terminal.symbol_info_tick = lambda symbol: pytest.fail("No quote allowed")
    sample = hb.read_terminal(terminal,["GBPUSD"])["GBPUSD"]
    assert sample["connection"] == expected and sample["quote_ms"] is None


def test_history_is_passive_and_shared(client,monkeypatch):
    calls = []
    def probe(symbols):
        calls.append(symbols)
        return hb.empty(symbols,"QUOTE_UNAVAILABLE","CONNECTED")
    monkeypatch.setattr(hb,"probe",probe)
    path="/api/market/mt5/heartbeat"
    assert client.get(path+"/history?symbol=GBPUSD").json()==[] and not calls
    assert client.get(path+"?symbol=bad%20symbol").status_code==422
    response=client.get(path+"?symbol=GBPUSD")
    assert response.headers["cache-control"]=="no-store"
    for _ in range(50):
        result=client.get(path+"?symbol=GBPUSD").json()
        if result["connection"]=="CONNECTED":
            break
        time.sleep(.01)
    assert result["freshness"]=="UNKNOWN" and result["connection"]=="CONNECTED"
    assert calls==[("GBPUSD",)]
    history=client.get(path+"/history?symbol=GBPUSD").json()
    assert len(history)==1 and history[0]["observed_ms"]==result["observed_ms"]
    assert not client.get(path+"/history?symbol=AUDUSD").json()


def test_heartbeat_cannot_extend_a_v6_limit(monkeypatch):
    import numpy as np
    from research_backend.app.midnight_execution import simulate
    from research_backend.app.strategy_midnight import rules_for
    rules=rules_for("reference")
    cfg=rules["variants"]["reference"]
    assert cfg["quote_max_age_ms"]==hb.QUOTE_LIMIT_MS==5000
    monkeypatch.setattr(hb,"now_ms",lambda:NOW+5001)
    status=hb.describe(hb.read_terminal(Terminal(),["AUDUSD"])["AUDUSD"],NOW+5001)
    assert status["connection"]=="CONNECTED" and status["freshness"]=="STALE"
    case=dict(id="x",variant="reference",symbol="AUDUSD",decision=NOW//1000,branch="long",
              decision_quote={"ms":NOW},events=[dict(state="qualified")],
              plan=dict(entry=70242,stop=70205,target=70316,risk=37))
    ticks=np.array([[NOW,70254,70256],[NOW+10226,70240,70242]])
    simulate([case],ticks,{},NOW//1000+600,NOW//1000+11,rules,cfg)
    assert case["events"][-1]["reason"]=="STALE_QUOTE"
    assert case["events"][-1]["ms"]==NOW+5001
    assert not any(e["state"]=="filled" for e in case["events"])

def test_recording_independent_of_browser_and_recovery(monkeypatch):
    import asyncio
    from research_backend.app.quote_recording import QuoteRecorder, RecordingConfig

    async def check():
        monitor = hb.Monitor()
        recorder = QuoteRecorder(monitor)
        wait = asyncio.Event()
        async def run(*args):
            await wait.wait()
        monkeypatch.setattr(recorder, "_run", run)
        monkeypatch.setattr(hb, "probe", lambda symbols: hb.empty(symbols, "NO_FEED_IDENTITY"))
        monkeypatch.setattr(hb, "record", lambda _: None)
        cfg = RecordingConfig(mode="TICKS", symbols=["GBPUSD"])
        await recorder.launch("recovery", cfg, recovery=True)
        assert not monitor.recordings and monitor.task is None
        await recorder.launch("live", cfg)
        assert list(monitor.recordings.values()) == [("GBPUSD",)]
        wait.set()
        await asyncio.gather(*recorder.tasks.values())
        assert not monitor.recordings
        await monitor.shutdown()
    asyncio.run(check())


def test_clock_lead_never_becomes_fresh_without_another_probe(monkeypatch):
    monkeypatch.setattr(hb,"now_ms",lambda: NOW-4500)
    sample = hb.read_terminal(Terminal(),["AUDUSD"])["AUDUSD"]
    for current in (NOW-4500,NOW+500):
        result = hb.describe(sample,current)
        assert result["connection"]=="CONNECTED"
        assert result["clock_lead_ms"]==4500 and result["freshness"]=="UNKNOWN"


def test_cancellation_report_uses_ledger_and_never_fabricates_heartbeat(tmp_path):
    import csv
    import json
    from scripts.midnight_v6_rerun import report

    event = dict(reason="STALE_QUOTE",ms=NOW+5001,last_quote_ms=NOW,max_age_ms=5000)
    case = dict(feed="exness:standard",symbol="AUDUSD",day="2026-06-12",
                id="one",replay="local",events=[event])
    (tmp_path/"candidates.jsonl").write_text(json.dumps(case))
    report(tmp_path,{}, {}, [])
    receipt = json.loads((tmp_path/"receipt.json").read_text())
    assert receipt["stale_cancellations"]==1
    with (tmp_path/"cancellations.csv").open() as f:
        row, = csv.DictReader(f)
    assert row["connectivity"]=="UNKNOWN" and row["quote"]=="STALE"


def test_monitor_shutdown_is_idempotent_and_prevents_respawn(monkeypatch):
    import asyncio

    async def check():
        monitor = hb.Monitor()
        started = asyncio.Event()
        release = asyncio.Event()

        def fake_probe(symbols):
            return hb.empty(symbols, "QUOTE_UNAVAILABLE", "CONNECTED")

        monkeypatch.setattr(hb, "probe", fake_probe)
        monkeypatch.setattr(hb, "record", lambda _: None)

        state = await monitor.observe("EURUSD")
        assert state["reason"] == "STARTING"
        assert monitor.task is not None

        await monitor.shutdown()
        assert monitor.closing is True
        assert monitor.task is None
        assert not monitor.leases and not monitor.recordings

        # Repeated shutdown must remain a safe no-op.
        await monitor.shutdown()
        assert monitor.task is None

        # Neither ensure_running, observe, nor track may respawn after shutdown.
        monitor.ensure_running()
        assert monitor.task is None

        after = await monitor.observe("GBPUSD")
        assert after["reason"] == "SHUTTING_DOWN"
        assert monitor.task is None

        async def tracked():
            started.set()
            await release.wait()

        bg = asyncio.create_task(tracked())
        monitor.track(bg, ("EURUSD",))
        assert monitor.task is None
        assert not monitor.recordings
        release.set()
        await bg

    asyncio.run(check())


def test_monitor_concurrent_shutdown_waits_for_drain_and_skips_record(monkeypatch):
    import asyncio
    import threading

    probe_entered = threading.Event()
    allow_probe_exit = threading.Event()
    recorded = []

    def blocking_probe(symbols):
        probe_entered.set()
        allow_probe_exit.wait(timeout=5)
        return hb.empty(symbols, "QUOTE_UNAVAILABLE", "CONNECTED")

    monkeypatch.setattr(hb, "probe", blocking_probe)
    monkeypatch.setattr(hb, "record", lambda samples: recorded.append(samples))

    async def check():
        monitor = hb.Monitor()
        await monitor.observe("EURUSD")
        assert await asyncio.to_thread(probe_entered.wait, 5)

        first = asyncio.create_task(monitor.shutdown())
        second = asyncio.create_task(monitor.shutdown())
        await asyncio.sleep(0.02)
        assert not first.done() and not second.done()

        allow_probe_exit.set()
        await asyncio.gather(first, second)
        assert monitor.task is None
        assert recorded == []

    asyncio.run(check())


def test_record_throttles_retention_delete_out_of_hot_path(client, monkeypatch):
    import sqlite3

    prune_calls = []
    monkeypatch.setattr(hb, "_last_prune_monotonic", None)
    monkeypatch.setattr(hb, "RETENTION_PRUNE_INTERVAL", 300.0)
    monkeypatch.setattr(hb, "prune_history", lambda cutoff_ms=None: prune_calls.append(cutoff_ms) or 0)

    clock = iter([100.0, 100.2, 100.4, 401.0])
    monkeypatch.setattr(hb, "_monotonic", lambda: next(clock))

    base_ms = hb.now_ms()
    for idx in range(4):
        sample = hb.empty(["EURUSD"], "QUOTE_UNAVAILABLE", "CONNECTED")
        sample["EURUSD"]["observed_ms"] = base_ms + idx * 1000
        hb.record(sample)

    assert len(prune_calls) == 2

    # Even if pruning fails, the hot insert must already be committed.
    def failing_prune(cutoff_ms=None):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(hb, "prune_history", failing_prune)
    monkeypatch.setattr(hb, "_monotonic", lambda: 800.0)
    extra = hb.empty(["GBPUSD"], "QUOTE_UNAVAILABLE", "CONNECTED")
    extra["GBPUSD"]["observed_ms"] = base_ms + 5000
    hb.record(extra)
    assert len(hb.history(symbol="GBPUSD", limit=10)) == 1
