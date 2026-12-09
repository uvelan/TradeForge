from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("month,offset", [(1, 2), (7, 3)])
def test_broker_quote_clock_respects_dst_and_true_staleness(month, offset):
    from research_backend.app.market import tick_quote

    instant = datetime(2026, month, 9, 12, tzinfo=UTC)
    raw = int((instant + timedelta(hours=offset)).timestamp()*1000)
    tick = SimpleNamespace(time_msc=raw, bid=1.3011, ask=1.3012)
    for age, stale in [(0, False), (45, True), (-20, True)]:
        reply = tick_quote("GBPUSD", tick, "MetaQuotes-Demo", instant + timedelta(seconds=age))
        assert datetime.fromisoformat(reply["as_of"]) == instant
        assert reply["stale"] is stale
    other = tick_quote("GBPUSD", tick, "Other server", instant + timedelta(hours=offset))
    assert not other["stale"]


def test_new_york_today_reaches_live_source_only(client, monkeypatch):
    from research_backend.app import strategy_midnight_runs as runs
    from research_backend.app.midnight_market import NY

    base = "/api/strategies/v1"
    definition = next(t["definition"] for t in client.get(base+"/templates").json() if t["id"]=="midnight-fvg")
    saved = client.post(base, json=definition).json()
    route = base + "/" + saved["strategy_id"]
    today = datetime.now(NY).date()
    visits = []
    def unavailable(record, symbol):
        visits.append((record["version_id"], symbol))
        raise RuntimeError("MT5 offline in test")
    monkeypatch.setattr(runs, "live_evaluation", unavailable)
    params = {"version":1, "symbol":"GBPUSD"}
    for result in (client.post(route+"/midnight-runs", json=params | {"day":str(today)}),
                   client.get(route+"/midnight-live", params=params)):
        assert result.status_code == 503 and "MT5 offline" in result.text
    assert visits == [(saved["version_id"], "GBPUSD")]*2
    assert client.post(route+"/midnight-runs",json=params | {"day":"2099-01-01"}).status_code == 422
    assert client.get(route+"/midnight-runs",params={"version":1}).json() == []

@pytest.mark.parametrize("variant", ["strict", "baseline"])
def test_monitor_advances_at_closed_bar_boundary(client, tmp_path, monkeypatch, variant):
    import json
    import sys
    from datetime import date

    import numpy as np
    import pyarrow.parquet as pq

    from research_backend.app import midnight_live
    from scripts.midnight_strategy_fixture import write_fixture

    manifest = write_fixture(tmp_path / "quotes")
    part = json.loads(manifest.read_bytes())["partitions"][0]
    ticks = pq.read_table(manifest.parent / part["file"]).to_pydict()
    raw = np.empty(len(ticks["ms"]), dtype=[("time_msc", "i8"), ("bid", "f8"), ("ask", "f8")])
    raw["time_msc"] = np.array(ticks["ms"]) + 3 * 3600_000  # Helsinki in June
    raw["bid"] = np.array(ticks["bid"]) / 100_000
    raw["ask"] = np.array(ticks["ask"]) / 100_000
    decision = 1780899120

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime.fromtimestamp(when, tz)

    class Terminal:
        COPY_TICKS_ALL = 0
        def initialize(self, timeout):
            return True
        def terminal_info(self):
            return SimpleNamespace(connected=True)
        def account_info(self):
            return SimpleNamespace(server="MetaQuotes-Demo")
        def symbol_select(self, symbol, selected):
            return symbol == "GBPUSD"
        def symbol_info_tick(self, symbol):
            return SimpleNamespace(time_msc=(when + 3*3600)*1000, bid=1.33040, ask=1.33042)
        def copy_ticks_range(self, symbol, start, end, flags):
            return raw[(raw["time_msc"] >= start.timestamp()*1000) & (raw["time_msc"] <= end.timestamp()*1000)]

    monkeypatch.setitem(sys.modules, "MetaTrader5", Terminal())
    monkeypatch.setattr(midnight_live, "datetime", Clock)
    base = "/api/strategies/v1"
    definition = next(t["definition"] for t in client.get(base+"/templates").json() if t["id"]=="midnight-fvg")
    definition.pop("effective_configuration")
    record = client.post(base,json=definition | {"variant": variant}).json()
    endpoint = f"{base}/{record['strategy_id']}/midnight-live"
    for when in [decision-3600, decision-1, decision, decision+6]:
        reply = client.get(endpoint,params={"version":1,"symbol":"GBPUSD"})
        assert reply.status_code == 200, reply.text
        result = reply.json()
        assert result["cutoff"] == when and result["variant"] == variant
        assert result["quote"]["stale"] is False and result["day"] == str(date(2026,6,8))
        assert all(event["at"] <= when for case in result["cases"] for event in case["events"])
        if when == decision-3600:
            assert result["phase"] == "before_session"
            if variant == "strict":
                assert result["summary"]["calendar"] == "PENDING_SESSION_OPEN"
        else:
            assert result["phase"] == "in_session"
            if variant == "strict":
                case = next(c for c in result["cases"] if c["id"] == "46784a119dd5b99fd057")
                assert ("plan" in case) == (when >= decision)
