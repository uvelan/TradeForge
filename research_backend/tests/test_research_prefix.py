"""The native price screen may use only the bars in its scheduled window."""

from copy import deepcopy

from test_research_lab import DAYS, ROOT, api, cash_api, session  # noqa: F401
from research_backend.app.markets import history, research_stream
from research_backend.app.markets.contracts import Session
from research_backend.app.markets.research_lab import MINUTE


def test_later_gap_and_revision_do_not_erase_morning_signal(api):
    full = session(DAYS[0])
    expected = research_stream.replay(full)
    assert len(expected) == 11 and expected[0]["side"] == "BUY"
    assert expected[0]["reason"] is None
    for n in (30, 60, 90, 151, 375):
        prefix = dict(full, bars=full["bars"][:n], through=full["start"] + n * MINUTE)
        assert research_stream.replay(prefix) == expected[:n // 30]
    changed = deepcopy(full)
    changed["bars"][31][5] += 1
    assert research_stream.replay(changed)[0] == expected[0]
    assert research_stream.replay(changed)[1]["id"] != expected[1]["id"]
    del changed["bars"][200]
    result = research_stream.replay(changed)
    assert result[0] == expected[0]
    assert result[6]["reason"] == "MINUTE_GAPS" and result[6]["signal"] is None
    assert result[7:] == expected[7:]


def test_partial_day_screen_does_not_claim_executable_trades(api):
    spec = Session(venue="NSE", symbol="TEST", day=DAYS[0])
    start, end = [int(t.timestamp()*1000) for t in spec.bounds]
    bars = [[t, 100, 100, 100, 100, 1000] for t in range(start, end, MINUTE)]
    bars[29][2] = bars[29][4] = 105
    bars[29][5] = 5000
    del bars[45]
    history.publish(spec, "KITE_NSE", "TRADE", "M1", bars, end)
    query = dict(venue="NSE", provider="KITE_NSE", symbols=["TEST"], start=DAYS[0], end=DAYS[0])
    report = api.post(ROOT + "/coverage", json=query).json()
    assert report["rows"][0]["status"] == "PARTIAL"
    url = ROOT + "/coverage/NSE/" + report["id"] + "/signals"
    screen = api.get(url, params={"offset": 0}).json()
    assert set(screen["headlines"]) == {"TEST", "*"}
    assert screen["headlines"]["TEST"] == {"items": [], "omitted": 0}
    assert screen["signals"][0]["side"] == "BUY" and screen["signals"][0]["reason"] is None
    assert screen["signals"][1]["reason"] == "MINUTE_GAPS"
    assert not screen["order_authority"] and screen["promotion"] == "BLOCKED"
    assert all("trade" not in s and s["clock"] == "PUBLISHED" for s in screen["signals"])
    assert api.get(url, params={"offset": -1}).status_code == 422
    assert api.get(url.replace("NSE", "BSE"), params={"offset": 0}).status_code == 404
