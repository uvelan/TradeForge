"""Actual recorder helper processes with a controlled, uninterruptible terminal."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import ModuleType, SimpleNamespace

import pytest

from research_backend.app import market, recording_worker as worker
from test_tick_recording import CONFIG, FEED, NOW, URL, db, rec
from tradeforge.market import MT5_LOCK


def install_adapter(folder, port, mode):
    """Executed only in the disposable interpreter. No native import."""
    (folder/"worker-pid").write_text(str(os.getpid()))
    mt = ModuleType("MetaTrader5")
    sys.modules["MetaTrader5"] = mt
    mt.COPY_TICKS_ALL = 0
    finished = []

    def barrier():
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.settimeout(None)
            sock.recv(1)

    def initialize(**kwargs):
        if mode == "init":
            barrier()
        if mode == "exit":
            os._exit(17)
        return True

    def history(symbol, *args):
        with (folder/"calls").open("a") as file:
            print(symbol, file=file)
        if mode == "block":
            barrier()
        finished.append(symbol)
        return []

    def account():
        if mode == "between" and finished:
            barrier()
        return SimpleNamespace(server="Changed" if mode == "changed" and finished else "MetaQuotes-Demo")

    mt.initialize = initialize
    mt.account_info = account
    mt.terminal_info = lambda: SimpleNamespace(connected=not (mode == "loss" and finished))
    mt.symbol_select = lambda *args: True
    mt.copy_ticks_range = history
    mt.symbol_info_tick = lambda s: history(s) or SimpleNamespace(bid=1., ask=1.1, time_msc=NOW)


@pytest.fixture
def native(tmp_path, monkeypatch):
    # Inject only the child terminal adapter. Keep the production lock, request,
    # deadline, process, response validation and cleanup paths intact.
    import inspect
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(6)
    fixture = SimpleNamespace(mode="block", processes=[], listener=listener, folder=tmp_path)
    real = subprocess.Popen
    bootstrap = """
import sys, os, socket, runpy
from pathlib import Path
from types import ModuleType, SimpleNamespace
""" + f"NOW={NOW}\n" + inspect.getsource(install_adapter)

    def start(cmd, **kwargs):
        assert cmd[1:3] == ["-m", "research_backend.app.recording_worker"]
        code = bootstrap + f"""
install_adapter(Path({str(tmp_path)!r}), {listener.getsockname()[1]}, {fixture.mode!r})
runpy.run_module("research_backend.app.recording_worker", run_name="__main__")
"""
        proc = real([cmd[0], "-c", code, cmd[3]], **kwargs)
        fixture.processes.append(proc)
        return proc

    adapter = ModuleType("MetaTrader5")
    adapter.initialize = lambda **kw: True
    adapter.terminal_info = lambda: SimpleNamespace(connected=True)
    adapter.account_info = lambda: SimpleNamespace(server="MetaQuotes-Demo", currency="USD")
    monkeypatch.setitem(sys.modules, "MetaTrader5", adapter)
    monkeypatch.setattr(subprocess, "Popen", start)
    try:
        yield fixture
    finally:
        listener.close()
        assert fixture.processes and all(p.poll() is not None for p in fixture.processes)
        assert int((tmp_path/"worker-pid").read_text()) == fixture.processes[-1].pid
        assert not MT5_LOCK.locked()


def calls(native):
    return (native.folder/"calls").read_text().splitlines()


def test_blocked_terminal_timeout_releases_lock(client, native):
    key = rec.claim(CONFIG)
    path = URL+"/"+key
    recorder = client.app.state.quote_recorder
    started = time.monotonic()
    future = client.portal.start_task_soon(recorder._run, key, CONFIG)
    with native.listener.accept()[0] as release, ThreadPoolExecutor(1) as pool:
        assert MT5_LOCK.locked()
        other = pool.submit(market.mt5_connection)
        future.result(16)
        assert other.result(1)["connected"]
        print("timeout plus cleanup seconds", time.monotonic()-started, "PID", native.processes[0].pid)
        info = rec.detail(key)
        assert info["reason"] == "SOURCE_TIMEOUT" and info["samples"] == 0
        assert native.processes[0].poll() is not None
        assert not MT5_LOCK.locked()
    assert calls(native) == ["EURUSD"]
    assert client.get(path+"/ticks").json()["items"] == []


@pytest.mark.parametrize("mode,action", [("block","stop"), ("between","stop"), ("block","shutdown"),
                                         ("init","stop"), ("block","sample")])
def test_cancel_at_terminal_boundary(client, native, mode, action, monkeypatch):
    native.mode = mode
    key = client.post(URL, json=CONFIG.model_dump() | ({"mode":"SAMPLES"} if action=="sample" else {})).json()["id"]
    with native.listener.accept()[0]:
        assert MT5_LOCK.locked()
        start = time.monotonic()
        if action == "shutdown":
            # Observe submission, before thread scheduling can hide a race
            # between the worker's SQLite reader and the final state write.
            submit = asyncio.to_thread
            reaped = []

            async def observe(func, *args, **kwargs):
                if func is rec.finish and args[0] == key:
                    reaped.append(native.processes[0].poll() is not None)
                return await submit(func, *args, **kwargs)

            monkeypatch.setattr(asyncio, "to_thread", observe)
            client.portal.call(client.app.state.quote_recorder.shutdown)
            assert reaped == [True]
        else:
            assert client.post(URL+"/"+key+"/stop").status_code == 200
        elapsed = time.monotonic()-start
        print(action, mode, "seconds", elapsed)
        assert elapsed < 3
    result = rec.detail(key)
    assert result["state"] == ("INTERRUPTED" if action=="shutdown" else "STOPPED")
    assert not result["samples"] and native.processes[0].poll() is not None
    if mode != "init":
        assert calls(native)==["EURUSD"]


@pytest.mark.parametrize("mode", ["exit", "loss", "changed"])
def test_terminal_failures(client, native, mode):
    native.mode = mode
    expected = worker.recording_source.FeedChanged if mode=="changed" else RuntimeError
    with pytest.raises(expected):
        asyncio.run(worker.request(rec.claim(CONFIG),"ticks",CONFIG.symbols,NOW,NOW+1000,FEED))
    if mode != "exit":
        assert calls(native) == ["EURUSD"]


def test_repeated_timeouts_then_success(client, native, monkeypatch):
    owner = rec.claim(CONFIG)
    async def check():
        threads = threading.active_count()
        monkeypatch.setattr(worker, "TIMEOUT", 3)
        for mode in ("init", "block", "block"):
            native.mode = mode
            with pytest.raises(TimeoutError):
                await worker.request(owner, "ticks", CONFIG.symbols, NOW, NOW+1000, FEED)
            with native.listener.accept()[0]:
                assert native.processes[-1].poll() is not None
            assert not MT5_LOCK.locked()
            assert threading.active_count() <= threads+1
        native.mode = "ok"
        assert await worker.request(owner, "ticks", CONFIG.symbols, NOW, NOW+1000, FEED) == (FEED, [])
        feed, quotes = await worker.request(owner, "samples", CONFIG.symbols)
        assert feed == FEED and len(quotes)==2
        assert calls(native) == ["EURUSD"]*2 + CONFIG.symbols*2
        print("threads start/end", threads, threading.active_count(), "helpers", len(native.processes),
              "alive", sum(p.poll() is None for p in native.processes))
    asyncio.run(check())


@pytest.mark.parametrize("field", ["owner", "request", "mode"])
def test_reject_replaced_worker_response(field):
    req = dict(owner="f"*32, request="a"*32, mode="ticks")
    with pytest.raises(RuntimeError, match="Unexpected"):
        worker._decode(json.dumps(req | {field:"old"}).encode(), req)


def test_unconfirmed_termination_quarantines_native_access():
    from tradeforge.market import TerminalLock

    gate = TerminalLock()
    process = SimpleNamespace(poll=lambda: None)
    with gate:
        gate.supervise(process)
    with pytest.raises(RuntimeError, match="cleanup"):
        gate.acquire(blocking=False)
    process.poll = lambda: 1
    with gate:
        assert gate.locked()
