from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from scripts import paper_engine, paper_reporting as reporting
from scripts.paper_viewer import app as viewer

ORIGIN = 1_700_000_000_123


def pulse(seq, delta=0, **kwargs):
    observed = dict(market_open=True, authorized=True, raw_fresh=True, eligible=False, admitted=False)
    return dict(schema=1, campaign="demo", revision="test", epoch="one", seq=seq, at=ORIGIN + delta,
                origin=ORIGIN, source="SYNTHETIC", paper_only=True, order_authority=False, enabled=False,
                phase="SIMULATING", healthy=True, heartbeat_current=True, halt=False,
                venues={"NSE": observed, "BSE": dict(observed, market_open=False, authorized=None)},
                books=paper_engine.initial(), **kwargs)


def test_minutes_deduplicate_and_do_not_count_an_unfinished_minute_as_a_gap():
    rows = [pulse(1), pulse(2, 10), pulse(3, 120_000)]
    report = reporting.window(rows[-1], rows, ORIGIN + 125_000)
    a, b = (report["books"][venue] for venue in ("NSE", "BSE"))
    assert a["observed"] == 2 and a["missed_complete"] == 1
    assert a["minutes"]["market_open"] == 2 and not b["minutes"]["market_open"]
    assert a["minutes"]["raw_fresh"] == 2 and a["minutes"]["eligible"] == 0
    assert b["unknown"]["authorized"] == 2
    assert report["number"] == 1 and report["source"] == "SYNTHETIC"


def test_account_for_a_prior_fill_settled_exactly_at_the_next_boundary_once():
    prior = pulse(99, reporting.DAY - 1)
    trade = dict(symbol="DEMO", signal_ms=1, opened_ms=2, closed_ms=None, realized=None, buy=1000)
    prior["books"]["NSE"]["trades"].append(trade)
    settled = pulse(100, reporting.DAY)
    settled["books"]["NSE"]["trades"].append(dict(trade, closed_ms=3, sell=1200, realized=175, fees=25))
    result = reporting.window(settled, [prior, settled], settled["at"])
    book = result["books"]["NSE"]
    assert result["number"] == 2 and result["start_ms"] == settled["at"]
    assert not book["fills"] and book["settled"] == 1
    assert (book["gross_paise"], book["fees_paise"], book["net_paise"]) == (200, 25, 175)
    later = reporting.window(settled, [settled], ORIGIN + 2 * reporting.DAY + 1000)
    assert not later["books"]["NSE"]["settled"]
    with pytest.raises(ValueError):
        reporting.window(settled, [settled], settled["at"])
    bad = deepcopy(settled)
    bad["books"]["NSE"]["trades"][0]["fees"] = 20
    with pytest.raises(ValueError):
        reporting.window(bad, [prior, bad], bad["at"])


@pytest.mark.parametrize("change", [
    {"order_authority": True}, {"source": "FORWARD"}, {"enabled": True},
    {"seq": 3}, {"seq": 1}, {"at": ORIGIN}, {"revision": "different"},
])
def test_reject_inconsistent_evidence(change):
    a, b = pulse(1), pulse(2, 100)
    b.update(change)
    with pytest.raises(ValueError):
        reporting.window(b, [a, b], ORIGIN + 101)


def test_report_api_is_disabled_by_default_and_never_uses_request_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADEFORGE_REHEARSAL_DIR", raising=False)
    api = TestClient(viewer, base_url="http://localhost")
    url = "/api/paper-rehearsal?profile=other&pin=other"
    assert api.get(url).status_code == 404
    monkeypatch.setenv("TRADEFORGE_REHEARSAL_DIR", str(tmp_path))
    monkeypatch.setenv("TRADEFORGE_REHEARSAL_PIN", "expected")
    assert api.get(url).status_code == 503

    def status(path, pin):
        assert path == tmp_path and pin == "expected"
        return pulse(1)

    monkeypatch.setattr(reporting.controller, "status", status)
    monkeypatch.setattr(reporting.controller, "now", lambda: ORIGIN + 10)
    monkeypatch.setattr(reporting, "_pages", lambda *a: [pulse(1)])
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "research"))
    assert api.get(url).status_code == 503
    monkeypatch.delenv("TRADEFORGE_DATA_DIR")
    response = api.get(url)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["source"] == "SYNTHETIC"
    assert response.json()["binding_version"] == 1 and response.json()["enabled"] is False
    assert "expected" not in response.text and str(tmp_path) not in response.text


def test_every_transition_and_due_without_bid_are_visible():
    first, second = pulse(1), pulse(2, 1000)
    for row, state in ((first, "PENDING"), (second, "FILLED")):
        row["books"]["NSE"]["decisions"]["30:INFY"] = {"state": state, "at": 123}
    second["books"]["NSE"]["trades"].append(
        dict(symbol="INFY", signal_ms=123, opened_ms=124, closed_ms=None, realized=None, buy=100)
    )
    second["venues"]["NSE"]["protection"] = "DUE_UNPRICED"
    book = reporting.window(second, [first, second], second["at"])["books"]["NSE"]
    assert [d["state"] for d in book["decisions"]] == ["PENDING", "FILLED"]
    assert len({d["id"] for d in book["decisions"]}) == 2
    assert len({d["decision_id"] for d in book["decisions"]}) == 1
    assert book["open"] == book["unpriced"] == 1 and book["due"]


def test_read_allows_later_tick_and_rechecks_health(tmp_path, monkeypatch):
    calls = []
    first, second = pulse(1), pulse(2, 100)
    unhealthy = dict(second, healthy=False, halt=True)
    states = iter([first, second, second, unhealthy])
    monkeypatch.setattr(reporting.controller, "status", lambda *_: next(states))
    monkeypatch.setattr(reporting.controller, "now", lambda: ORIGIN + 200)

    def pages(profile, pin, summary, upper):
        calls.append(summary.last and summary.last["seq"])
        return [first if upper == 1 else second]

    monkeypatch.setattr(reporting, "_pages", pages)
    with pytest.raises(ValueError, match="New checkpoint"):
        reporting.report(tmp_path, "test")
    result = reporting.report(tmp_path, "test")
    assert result["halt"] and not result["healthy"] and calls == [None, 1]


def test_standalone_viewer_has_no_operational_routes_or_providers(monkeypatch):
    import subprocess
    import sys
    monkeypatch.delenv("TRADEFORGE_REHEARSAL_DIR", raising=False)
    subprocess.run([sys.executable, "-B", "-c", """
import sys
from fastapi.testclient import TestClient
from scripts.paper_viewer import app
with TestClient(app, base_url="http://127.0.0.1") as client:
    assert client.get("/api/health").json() == {"viewer": "synthetic"}
    assert client.get("/api/paper-rehearsal").status_code == 404
    assert client.get("/research/api/operations/jobs").status_code == 404
    assert client.post("/api/paper-rehearsal").status_code == 405
    assert "tradeforge.api" not in sys.modules
    assert "research_backend.app.main" not in sys.modules
    assert "research_backend.app.markets.providers" not in sys.modules
"""], check=True, timeout=30)
