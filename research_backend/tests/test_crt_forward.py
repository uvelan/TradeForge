"""Prospective EURUSD tests run on artificial quotes without a broker or a network."""
from datetime import UTC, date, datetime, timedelta
import json
from types import SimpleNamespace

import numpy as np
import pytest

from research_backend.app import crt_forward as fw, crt_forward_quotes as quotes
from research_backend.tests.test_crt_phase7 import ARM, DAY, OPEN, example

URL = "/api/three-candle-crt/forward"


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setattr(fw.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(fw, "now", lambda: datetime(2026, 12, 14, 20, tzinfo=UTC))
    monkeypatch.setattr(quotes, "capture", lambda *args: pytest.fail("Unexpected capture"))


def streams():
    sample = example()
    t = OPEN-14*3600
    prior = np.array([[s*1000,85,86] for s in range(t-86400,t,300)], dtype=np.int64)

    def leg(peer):
        rows = []
        for h in sample["hours"][:13]:
            for i in range(12):
                p = {1:h.l, 2:h.h}.get(i,h.o)
                rows.append([(h.t+i*300)*1000, p, p+1])
        for bar in sample["paired_five" if peer else "five"]:
            for i,p in enumerate([bar.o,bar.l,bar.h,bar.c]):
                rows.append([bar.t*1000+i,p,p+1])
        rows.extend(sample["quotes"].tolist())
        rows.extend([[s*1000,155,156] for s in range(ARM+300,t+86400,300)])
        return np.array(rows, dtype=np.int64)

    return dict(prior=prior, primary=leg(False), peer=leg(True))


def test_first_full_session_rollover_weekends_dst():
    assert fw.first_day(datetime(2026,12,14,21,59,tzinfo=UTC)) == DAY
    assert fw.first_day(datetime(2026,12,14,22,tzinfo=UTC)) == DAY + fw.engine.DAY
    assert fw.first_day(datetime(2026,12,18,13,tzinfo=UTC)) == date(2026,12,21)
    assert fw.first_day(datetime(2026,12,20,22,tzinfo=UTC)) == date(2026,12,22)
    assert fw.due(DAY).hour == 22
    summer = date(2026,6,8)
    assert fw.due(summer).hour == 21
    assert quotes.windows(summer)["prior"][2] == fw.stamp(date(2026,6,5),17)


def test_paper_only_registration_and_independent_feed_catchup(client, monkeypatch):
    assert client.get(URL).json()["runs"] == []
    for change in ({"symbol":"GBPUSD"}, {"live_execution":True}, {"first_day":"2025-01-01"},
                   {"extra_cost_points":0}, {"use_fvg":True}, {"broker":"mt5"}):
        assert client.post(URL+"/start", json=change).status_code == 422
    doc = client.post(URL+"/start", json={}).json()
    assert doc["first_day"] == str(DAY)
    assert doc["policy"].items() >= dict(symbol="EURUSD", peer="GBPUSD", smt_reference="session",
        require_daily=True, first_hour=7, use_fvg=False, timing="intrabar", reward_r=2, extra_cost_points=5,
        live_execution=False).items()
    assert client.post(URL+"/start", json={}).status_code == 409
    clock = fw.due(DAY)-timedelta(seconds=1)
    monkeypatch.setattr(fw, "now", lambda: clock)
    assert not fw.advance("mt5") and not fw.advance("exness")
    clock += timedelta(seconds=1)
    calls = []

    def capture(broker, day):
        assert day == DAY
        calls.append(broker)
        if calls == ["exness"]:
            raise quotes.Pending("Awaiting publication")
        return streams()

    monkeypatch.setattr(quotes, "capture", capture)
    assert not fw.advance("exness")
    assert fw.advance("mt5")
    assert not fw.advance("mt5") and not fw.advance("exness")
    assert calls == ["exness","mt5"]
    feeds = client.get(URL).json()["feeds"]
    assert feeds["exness"]["pending"]["reason"] == "Awaiting publication"
    assert feeds["exness"]["cases"] == []
    case, = feeds["mt5"]["cases"]
    assert case["fill_ms"] == ARM*1000+1 and case["armed_ms"] == ARM*1000
    assert case["gross_points"] == 42 and case["points"] == 37 and case["spread"] == 1
    assert case["r"] == pytest.approx(37/21)
    assert case["inputs"]["peer"]["symbol"] == "GBPUSD"
    clock += timedelta(seconds=fw.RETRY_SECONDS)
    assert fw.advance("exness")
    assert fw.snapshot()["feeds"]["exness"]["summary"] == feeds["mt5"]["summary"]
    assert fw.snapshot()["feeds"]["exness"]["pending"] is None
    assert client.post(URL+"/stop", json={"run":doc["run"]}).json()["stopped"]
    clock += timedelta(days=2)
    assert not fw.advance("mt5")
    new = client.post(URL+"/start", json={}).json()
    assert new["run"] != doc["run"] and new["feeds"]["mt5"]["cases"] == []
    assert client.post(URL+"/stop", json={"run":doc["run"]}).status_code == 409
    assert client.get(URL, params={"run":doc["run"]}).json()["feeds"]["mt5"]["cases"] == [case]
    assert client.get(URL, params={"run":"../old"}).status_code == 404


def test_stop_during_capture_and_policy_change_block_publication(monkeypatch):
    run = fw.start(fw.Start())["run"]
    monkeypatch.setattr(fw, "now", lambda: fw.due(DAY))
    monkeypatch.setitem(fw.OPTIONS,"extra_cost_points",0)
    assert not fw.advance("mt5") and fw.snapshot()["policy_changed"]
    monkeypatch.setitem(fw.OPTIONS,"extra_cost_points",5)

    def stop(*args):
        fw.stop_run(fw.Stop(run=run))
        return streams()

    monkeypatch.setattr(quotes, "capture", stop)
    assert not fw.advance("mt5") and fw.snapshot()["feeds"]["mt5"]["cases"] == []


def test_competing_capture_cannot_replace_receipt_and_restart_continues_chain(monkeypatch):
    fw.start(fw.Start())
    monkeypatch.setattr(fw, "now", lambda: fw.due(DAY + fw.engine.DAY))
    calls = []

    def capture(broker, day):
        calls.append(day)
        data = streams()
        if len(calls) == 1:
            # Another process finishes the same day while the first is still reading.
            assert fw.advance(broker)
            data["peer"] = data["peer"][:0]
        for q in data.values():
            q[:, 0] += (day-DAY).days*86_400_000
        return data

    monkeypatch.setattr(quotes, "capture", capture)
    assert not fw.advance("mt5")
    first, = fw.snapshot()["feeds"]["mt5"]["cases"]
    assert first["status"] == "target"
    assert fw.advance("mt5")
    assert not fw.advance("mt5")
    snapshot = fw.snapshot()
    assert calls == [DAY, DAY, DAY+fw.engine.DAY]
    assert snapshot["feeds"]["mt5"]["summary"]["closed"] == 2
    assert snapshot["feeds"]["exness"]["cases"] == []
    folder = fw.registrations()[0].parent / "mt5"
    assert fw.read(folder/f"{DAY+fw.engine.DAY}.json")["previous"] == first["receipt_sha256"]


def test_changed_source_during_fetch_never_publishes(monkeypatch):
    fw.start(fw.Start())
    monkeypatch.setattr(fw, "now", lambda: fw.due(DAY))

    def capture(*args):
        monkeypatch.setattr(fw, "code_digest", lambda: "updated")
        return streams()

    monkeypatch.setattr(quotes, "capture", capture)
    assert not fw.advance("exness")
    assert fw.snapshot()["policy_changed"]
    assert fw.snapshot()["feeds"]["exness"]["cases"] == []


def test_tamper_blocks_summary(client,monkeypatch):
    fw.start(fw.Start())
    monkeypatch.setattr(fw, "now", lambda: fw.due(DAY))
    monkeypatch.setattr(quotes, "capture", lambda *args: streams())
    assert fw.advance("exness")
    file = fw.registrations()[0].parent/"exness"/f"{DAY}.json"
    receipt = json.loads(file.read_bytes())
    receipt["case"]["points"] = 500
    file.write_text(json.dumps(receipt))
    assert client.get(URL).status_code == 409


def test_unpriced_exit_no_simulated_profit_and_missing_peer_no_fill():
    q = streams()
    q["primary"] = q["primary"][q["primary"][:,0] <= ARM*1000+1]
    c = fw.score("mt5",DAY,q)["case"]
    assert c["status"] == "unresolved_fill" and "r" not in c and "points" not in c
    q["peer"] = q["peer"][:0]
    assert fw.score("mt5",DAY,q)["case"]["status"] == "data_gap"
    q["peer"] = np.array([[ARM*1000,120,119]],dtype=np.int64)
    with pytest.raises(ValueError):
        fw.score("mt5",DAY,q)


def test_exness_rejects_unpublished_tail_and_slices_both_months(monkeypatch):
    day = date(2026,12,1)
    calls = []
    def month(symbol, first):
        calls.append((symbol, first.month))
        ms = [int(datetime(2026,first.month,1,tzinfo=UTC).timestamp()*1000)]
        for sym,start,end in quotes.windows(day).values():
            if sym == symbol:
                ms.extend(t for t in (start*1000, end*1000-1, end*1000)
                          if datetime.fromtimestamp(t/1000, UTC).month == first.month)
        ms = np.array(sorted(set(ms)),dtype=np.int64)
        return ms,ms*0+100,ms*0+101
    monkeypatch.setattr(quotes, "_month", month)
    q = quotes._exness(day)
    assert len(calls)==4
    for key,(_,start,end) in quotes.windows(day).items():
        assert q[key][0,0]==start*1000 and q[key][-1,0]==end*1000-1
    future = date(2099,12,1)
    monkeypatch.setattr(quotes, "_month", lambda *args:(np.array([1]),)*3)
    with pytest.raises(quotes.Pending):
        quotes._exness(future)


def test_mt5_reads_only_matching_demo_feed(monkeypatch):
    q = streams()
    fake = SimpleNamespace(account_info=lambda:SimpleNamespace(server="wrong"),
        terminal_info=lambda:SimpleNamespace(connected=True),
        symbol_info=lambda sym:SimpleNamespace(digits=5,point=1e-5,trade_tick_size=1e-5))
    with pytest.raises(RuntimeError):
        quotes._metaquotes(fake, DAY)
    fake.account_info=lambda:SimpleNamespace(server="MetaQuotes-Demo")
    calls = []
    def ticks(mt,symbol,start,end):
        calls.append((symbol,start,end))
        return q[next(k for k,v in quotes.windows(DAY).items() if v==calls[-1])]
    monkeypatch.setattr(quotes, "_ticks", ticks)
    assert quotes._metaquotes(fake, DAY).keys()==q.keys()
    assert calls==list(quotes.windows(DAY).values())
