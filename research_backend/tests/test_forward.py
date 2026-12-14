from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from research_backend.app import db, forward_routes, tick_capture
from research_backend.app import forward_store as store
from research_backend.app import quote_recording as rec
from research_backend.app.tick_history import Tick
from research_backend.tests.portfolio_fixture import BARS, BASE, LIMITS

ROOT = "/api/paper/forward"
ORDER = {
    "symbol": "EURUSD",
    "side": "BUY",
    "kind": "MARKET",
    "stop_points": 100,
    "target_points": 200,
    "expiry_seconds": 120,
}
worker = forward_routes.process


def post(client, path, data):
    r = client.post(path, json=data)
    assert r.is_success, r.text
    return r.json()


class Tape:
    def __init__(self):
        self.now = BASE - 15000

    def start(self, symbols=("EURUSD",)):
        self.symbols = list(symbols)
        with db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.key = rec.claim_locked(
                conn,
                rec.RecordingConfig(mode="TICKS", symbols=self.symbols, minutes=14),
                None,
                self.now,
            )
        self.add()
        return self.key

    def add(self, bid=110000, spread=10, *, late=False, empty=False):
        self.now += 15000
        w = tick_capture.next_window(self.key, self.now)
        stamp = w.cursor + 100
        rows = (
            []
            if empty
            else [
                Tick(
                    s,
                    stamp,
                    stamp,
                    self.now,
                    0,
                    bid / 100000,
                    (bid + spread) / 100000,
                    0.0,
                    0,
                    0.0,
                    6,
                )
                for s in self.symbols
            ]
        )
        if late:
            stamp = w.cursor - 500
            rows.insert(
                0, Tick("EURUSD", stamp, stamp, self.now, 0, 2.0, 2.001, 0.0, 0, 0.0, 6)
            )
        assert (
            tick_capture.commit(w, "fixture-only", rows)
            or db.one("SELECT state FROM quote_recordings WHERE id=?", (self.key,))[
                "state"
            ]
            == "COMPLETE"
        )

    def run(self, live=None):
        for bar in BARS:
            for p in bar:
                self.add(p)
                if live:
                    assert store.step(live)
        for _ in range(3):
            self.add()
            if live:
                assert store.step(live)

    def config(self, **changes):
        return {
            "name": "Desk",
            "command_id": uuid4().hex,
            "recording": self.key,
            "mode": "FORWARD",
            "limits": LIMITS,
        } | changes


@pytest.fixture
def tape(monkeypatch):
    t = Tape()
    monkeypatch.setattr(forward_routes, "process", lambda mode: False)
    monkeypatch.setattr(store, "now", lambda: t.now)
    monkeypatch.setattr(tick_capture, "time_ns", lambda: t.now * 1_000_000)
    return t


def control(action, revision=0, **kwargs):
    return dict(command_id=uuid4().hex, action=action, revision=revision, **kwargs)


def test_forward_manual_uses_new_ticks_once_and_audits(tape, client):
    tape.start()
    req = tape.config()
    key = post(client, ROOT, req)["id"]
    path = ROOT + "/" + key
    assert post(client, ROOT, req)["id"] == key
    assert client.post(ROOT, json=tape.config()).status_code == 409
    quote = post(client, path + "/preview?revision=0", ORDER)
    assert quote["quantity"] == 50000
    order = control("ORDER", order=ORDER)
    first = post(client, path + "/commands", order)
    assert first == post(client, path + "/commands", order)
    assert (
        client.post(
            path + "/commands", json=order | {"order": ORDER | {"side": "SELL"}}
        ).status_code
        == 409
    )
    assert client.post(path + "/commands", json=control("PAUSE")).status_code == 409
    assert not store.step(key)
    tape.add(late=True)
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(store.step, [key, key])) == 1
    detail = client.get(path).json()
    assert detail["state"]["ignored_late"] == 1
    assert detail["state"]["positions"]["EURUSD"]["entry"] == 110010
    post(client, path + "/commands", control("HALT"))
    assert client.get(path).json()["state"]["status"] == "LIQUIDATING"
    tape.add(110030)
    assert store.step(key)
    assert not store.step(key)
    state = client.get(path).json()["state"]
    assert state["cash"] == 1001000 and state["status"] == "HALTED"
    assert state["closed"] == state["wins"] == 1
    assert post(client, path + "/audit", {})["cash"] == 1001000
    assert [e["kind"] for e in client.get(path + "/events").json()] == [
        "CLOSE",
        "HALT",
        "ENTRY",
        "SUBMIT",
    ]
    assert not db.rows("select * from paper_sessions")
    assert len(db.rows("select * from lab_notices where kind='FORWARD'")) == 3


def test_pause_cancels_pending_but_keeps_protection(tape, client):
    tape.start(("EURUSD", "GBPUSD"))
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    assert worker()
    post(
        client,
        path + "/commands",
        control(
            "ORDER",
            1,
            order=ORDER | {"symbol": "GBPUSD", "kind": "LIMIT", "price": 109000},
        ),
    )
    post(client, path + "/commands", control("PAUSE", 2))
    assert (
        client.post(
            path + "/commands", json=control("ORDER", 3, order=ORDER)
        ).status_code
        == 409
    )
    tape.add(109900)
    assert worker()
    s = client.get(path).json()["state"]
    assert (
        s["status"] == "PAUSED"
        and not s["orders"]
        and not s["positions"]
        and s["closed"] == 1
    )
    post(client, path + "/commands", control("RUN", 3))
    assert post(client, path + "/audit", {})["cash"] == 994500


def test_no_current_quote_no_fill_or_fabricated_closure(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    assert store.step(key)
    tape.now += 17000
    assert client.post(path + "/preview?revision=1", json=ORDER).status_code == 409
    assert store.step(key)
    assert client.get(path).json()["state"]["halt"] == "STALE_FEED"
    with db.transaction() as conn:
        conn.execute(
            "UPDATE quote_recordings SET state='STOPPED' WHERE id=?", (tape.key,)
        )
    assert store.step(key)
    state = client.get(path).json()["state"]
    assert state["status"] == "UNPRICED" and state["positions"] and state["closed"] == 0
    assert post(client, path + "/audit", {})["cash"] == 1000000


def test_same_strategy_backtest_and_forward(tape, client):
    version = post(client, "/api/strategies/v1", client.get(ROOT + "/template").json())[
        "version_id"
    ]
    tape.start()
    tape.run()
    ref = post(client, ROOT, tape.config(mode="BACKTEST", versions=[version]))["id"]
    for _ in range(10):
        if not store.step(ref):
            break
    past = client.get(ROOT + "/" + ref).json()
    assert past["state"]["status"] == "COMPLETE"
    assert past["state"]["closed"] > 0, past
    post(client, ROOT + "/" + ref + "/audit", {})
    tape.now += 60000
    tape.start()
    cfg = tape.config(versions=[version], benchmark=ref)
    assert (
        client.post(ROOT, json=cfg | {"limits": LIMITS | {"trade_bps": 25}}).status_code
        == 409
    )
    key = post(client, ROOT, cfg)["id"]
    tape.run(key)
    assert store.step(key)
    live = client.get(ROOT + "/" + key).json()
    assert live["metrics"] == past["metrics"]
    assert (
        live["benchmark"]["delta"] == 0
        and live["benchmark"]["status"] == "SMALL_SAMPLE"
    )
    events = client.get(ROOT + "/" + key + "/events").json()
    entry = next(e for e in events if e["kind"] == "ENTRY")
    submit = next(e for e in events if e["kind"] == "SUBMIT")
    assert entry["ms"] > submit["ms"]
    post(client, ROOT + "/" + key + "/audit", {})


def test_reject_historical_and_extra_input(tape, client):
    tape.start()
    assert client.post(ROOT, json=tape.config(mode="BACKTEST")).status_code == 409
    assert client.post(ROOT, json=tape.config(balance=1)).status_code == 422
    tape.now += 31000
    assert client.post(ROOT, json=tape.config()).status_code == 409


def test_rollback_and_tampering(tape, client, monkeypatch):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    with monkeypatch.context() as m:
        m.setattr(
            store, "notify", lambda *_: (_ for _ in ()).throw(RuntimeError("rollback"))
        )
        with pytest.raises(RuntimeError):
            store.step(key)
    assert len(client.get(path + "/events").json()) == 1
    assert store.step(key)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE forward_heads SET state=json_set(state,'$.cash',5) WHERE run=?",
            (key,),
        )
    assert client.get(path).status_code == 409
    assert client.post(path + "/audit", json={}).status_code == 409


def test_fresh_process_resumes_and_reconciles(tape, client):
    import subprocess
    import sys

    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    code = """
import sys
from pathlib import Path
sys.modules['MetaTrader5']=None
from research_backend.app import db,forward_store
db.DATABASE=Path(sys.argv[1])
forward_store.now=lambda:int(sys.argv[3])
assert forward_store.step(sys.argv[2])
assert not forward_store.step(sys.argv[2])
print(forward_store.audit(sys.argv[2])['chain'])
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(db.DATABASE), key, str(tape.now)],
        capture_output=True,
        text=True,
        check=True,
    )
    data = client.get(path).json()
    assert result.stdout.strip() == data["chain"]
    assert data["state"]["positions"]["EURUSD"]["quantity"] == 50000
    tape.add(110230)
    assert store.step(key)
    assert post(client, path + "/audit", {})["cash"] == 1011000


def test_halt_fences_queued_quotes(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    assert store.step(key)
    tape.add(110050)
    post(client, path + "/commands", control("HALT"))
    assert store.step(key)
    assert client.get(path).json()["state"]["status"] == "LIQUIDATING"
    tape.add(110030)
    assert store.step(key)
    assert post(client, path + "/audit", {})["cash"] == 1001000


def test_manual_reduction_and_close(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add()
    assert store.step(key)
    pos = client.get(path).json()["state"]["positions"]["EURUSD"]
    post(
        client,
        path + "/commands",
        control("EXIT", 1, order_id=pos["order_id"], quantity=20000),
    )
    tape.add(110030)
    assert store.step(key)
    post(client, path + "/commands", control("EXIT", 2, order_id=pos["order_id"]))
    tape.add(110050)
    assert store.step(key)
    assert post(client, path + "/audit", {})["cash"] == 1001600
    assert client.get(path).json()["state"]["curve"] == [0, 1600]


def test_spread_rechecked_and_delayed_feed_disarms(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    post(client, path + "/commands", control("ORDER", order=ORDER))
    tape.add(spread=45)
    assert worker()
    assert client.get(path + "/events").json()[0]["kind"] == "REJECT"
    tape.add()
    assert worker()
    post(client, path + "/commands", control("ORDER", 1, order=ORDER))
    tape.add()
    tape.now += 16000
    assert worker()
    assert client.get(path).json()["state"]["status"] == "HALTED"
    assert post(client, path + "/audit", {})["cash"] == 1000000


def test_drift_requires_unmanaged_sample(tape, client):
    from research_backend.app.forward_engine import comparison

    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    state = client.get(ROOT + "/" + key).json()["state"]
    ref = {"metrics": {"closed": 30, "expectancy": 100}}
    state.update(closed=29, closed_net=0)
    assert comparison(state, ref)["status"] == "SMALL_SAMPLE"
    state["closed"] = 30
    assert comparison(state, ref)["status"] == "BELOW_BASELINE"
    state["manual"] = True
    assert comparison(state, ref)["status"] == "MANAGED"


def test_damaged_account_is_quarantined(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    with db.transaction() as conn:
        conn.execute("UPDATE forward_heads SET digest='tampered' WHERE run=?", (key,))
    assert not worker()
    assert "integrity" in client.get(ROOT).json()[0]["error"]
    assert not worker()
    assert len(db.rows("select * from lab_notices where kind='FORWARD'")) == 1


def test_preview_and_submit_recheck_after_worker_catches_up(tape, client, monkeypatch):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    tape.add(110015)
    waits = []

    def catch_up(delay):
        waits.append(delay)
        # The worker must be able to publish before the API resumes.
        assert store.step(key)

    monkeypatch.setattr(forward_routes, "sleep", catch_up)
    preview = post(client, path + "/preview?revision=0", ORDER)
    assert preview["entry"] == 110025 and preview["quantity"] == 50000
    tape.add(110025)
    order = control("ORDER", order=ORDER)
    receipt = post(client, path + "/commands", order)
    assert receipt == post(client, path + "/commands", order)
    assert len(waits) == 2
    state = client.get(path).json()["state"]
    assert not state["positions"] and len(state["orders"]) == 1
    tape.add(110030)
    assert store.step(key)
    assert client.get(path).json()["state"]["positions"]["EURUSD"]["entry"] == 110040
    post(client, path + "/audit", {})


def test_window_wait_honors_concurrent_halt(tape, client, monkeypatch):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    tape.add()

    def interrupt(delay):
        post(client, path + "/commands", control("HALT"))

    monkeypatch.setattr(forward_routes, "sleep", interrupt)
    response = client.post(path + "/commands", json=control("ORDER", order=ORDER))
    assert response.status_code == 409
    state = client.get(path).json()["state"]
    assert state["halt"] and not state["orders"] and not state["positions"]


def test_unresolved_or_multiple_windows_still_block(tape, client, monkeypatch):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    path = ROOT + "/" + key
    tape.now -= 7500
    tape.add()
    clock = iter([0.0, 0.1, 1.0])
    waits = []
    monkeypatch.setattr(forward_routes, "monotonic", lambda: next(clock))
    monkeypatch.setattr(forward_routes, "sleep", waits.append)
    response = client.post(path + "/commands", json=control("ORDER", order=ORDER))
    assert response.status_code == 409 and "synchronized" in response.text
    assert len(waits) == 1
    tape.now -= 7500  # Two pending windows with a still-fresh initial quote.
    tape.add()
    monkeypatch.setattr(forward_routes, "monotonic", lambda: 0.0)
    assert client.post(path + "/preview?revision=0", json=ORDER).status_code == 409
    assert len(waits) == 1
    state = client.get(path).json()["state"]
    assert state["operator"] == 0 and not state["orders"]
