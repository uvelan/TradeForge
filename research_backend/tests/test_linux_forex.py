"""Linux fixtures require neither archived broker files nor external network access."""

import hashlib
import lzma
import struct

import httpx
import pytest
from test_forward import tape as tape
from test_forward_review import finish, post, review
from test_practice_bundle import COACH, ROUTE, answer

from research_backend.app import coach, db, dukascopy_source as source, execution_studies, recording_watch

PATH = "/api/market/import/dukascopy-hour"
HOUR = {"symbol": "EURUSD", "day": "2025-01-02", "hour": 3}


def serve(monkeypatch, status, data):
    calls = []

    def handle(request):
        calls.append(str(request.url))
        return httpx.Response(status, stream=httpx.ByteStream(data))

    client_type = httpx.Client
    monkeypatch.setattr(source.httpx, "Client", lambda **kwargs: client_type(
        transport=httpx.MockTransport(handle), **kwargs
    ))
    return calls


def test_hourly_download_pins_file_and_prevents_replacement(client, monkeypatch):
    raw = struct.pack(">IIIff", 123, 108140, 108120, 2, 1)
    data = lzma.compress(raw, format=lzma.FORMAT_ALONE)
    calls = serve(monkeypatch, 200, data)
    original = post(client, PATH, HOUR)
    assert calls == ["https://datafeed.dukascopy.com/datafeed/EURUSD/2025/00/02/03h_ticks.bi5"]
    assert original["source"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert not original["live"] and original["quality"]["valid_ticks"] == 1
    assert len(original["candle_datasets"]) == 4
    assert post(client, PATH, HOUR) == original
    monkeypatch.setattr(source, "download", lambda _: lzma.compress(raw + raw))
    assert client.post(PATH, json=HOUR).status_code == 422
    assert len(db.rows("SELECT * FROM historical_imports")) == 1


@pytest.mark.parametrize("change", [
    {"day": "9999-12-31"}, {"day": "2025-02-29"}, {"hour": True},
    {"hour": 24}, {"symbol": "../ABC"}, {"url": "https://example.invalid"},
])
def test_invalid_hour_never_downloads(client, monkeypatch, change):
    monkeypatch.setattr(source, "download", lambda _: pytest.fail("unexpected download"))
    assert client.post(PATH, json=HOUR | change).status_code == 422


@pytest.mark.parametrize(("code", "raw", "expected"), [
    (200, b"", 404), (404, b"", 404), (302, b"", 502), (503, b"", 502),
    (200, b"bad", 422), (200, b"too big", 502),
])
def test_gap_or_corruption_does_not_publish(client, monkeypatch, code, raw, expected):
    monkeypatch.setattr(source, "MAX_BYTES", 4)
    calls = serve(monkeypatch, code, raw)
    assert client.post(PATH, json=HOUR).status_code == expected
    assert len(calls) == 1 and not db.rows("SELECT * FROM historical_imports")


@pytest.mark.parametrize(("kind", "middle", "last"), [
    ("BREAK_RETEST", (9, 13, 12), (10, 13, 12)),
    ("INSIDE_BREAK", (6, 9, 8), (7, 12, 11)),
    ("SWEEP_SHIFT", (4, 9, 7), (6, 13, 12)),
])
@pytest.mark.parametrize("direction", ["UP", "DOWN"])
def test_strict_three_bar_rules(kind, middle, last, direction):
    def bar(low, high, close):
        if direction == "DOWN":
            low, high, close = 20 - high, 20 - low, 20 - close
        return {"open_ms": 0, "bid": dict(low=low, high=high, close=close)}

    rule = recording_watch.Rule(name="Example", kind=kind, direction=direction)
    bars = [bar(5, 10, 8), bar(*middle), bar(*last)]
    assert rule.width == 3
    assert recording_watch.evaluate(rule, bars)[0] == direction
    assert recording_watch.evaluate(rule, bars[:2] + [bar(8, 12, 10)]) is None
    if kind == "SWEEP_SHIFT":
        assert recording_watch.evaluate(rule, [bars[0], bar(4, 11, 8), bars[-1]]) is None


def test_coach_focus_uses_receipts_without_answer_leak(client, monkeypatch):
    monkeypatch.setattr(coach, "now", lambda: 1000000)
    post(client, ROUTE, answer(client, correct=False) | {"confidence": "LOW"})
    key = list(coach.COURSE)[1]
    receipt = post(client, COACH + "/" + key + "/attempts", answer(client, key, False))
    monkeypatch.setattr(coach, "now", lambda: 1600001)
    overview = client.get(COACH).json()
    assert overview["recommended"] == key
    assert overview["skills"][1]["recent"] == {
        "attempts": 1, "misses": 1, "high_confidence_errors": 1,
        "miss_streak": 1, "last_miss": receipt["journal_id"],
    }


def test_attribution_and_period_split_reconcile(tape, client):
    first = finish(tape, client, partial=True, fee=100)
    second = finish(tape, client, side="SELL", fee=100)
    data = review(client, second, first)
    result = data["execution"]
    assert result["review_digest"] == data["digest"]
    assert [r["net"] for r in result["cohorts"]] == [t["net"] for t in data["trades"]]
    assert result["fills"] == 5 and result["slippage_cents"] == 0
    # A 100-cent commission per lot reduces the 50 USD risk budget to 49 steps.
    assert result["spread_half_cents"] == 1960
    assert result["midpoint_half_cents"] - 1960 == 2 * (data["summary"]["net"] + result["fee_cents"])
    assert 0 <= result["p95_receipt_ms"] <= result["max_receipt_ms"]


@pytest.mark.parametrize("direction", [1, -1])
def test_delayed_exit_never_advances_a_later_request(direction):
    entry = dict(ms=0, price=100000, fee=0, quantity=4000, side="BUY" if direction == 1 else "SELL",
                 stop=100000 - direction * 200, target=100000 + direction * 200)
    trade = {"net": 0, "fills": [
        entry,
        {"quote": {"sequence": 1}, "quantity": 1000, "reason": "REDUCE"},
        {"quote": {"sequence": 2}, "quantity": 3000, "reason": "CLOSE"},
    ]}
    def ticks():
        for seq in range(1, 5):
            bid = 100000 if direction == 1 else 99990
            yield dict(symbol="EURUSD", market_utc_ms=seq * 10, received_utc_ms=seq * 10,
                       ordinal=0, sequence=seq, bid=bid / 100000, ask=(bid + 10) / 100000)

    limits = dict(slippage_points=0, fee_cents_per_lot=0)
    config = execution_studies.Scenario(run="FW-" + "0" * 32, chain="1" * 64, seq=1, capacity=2000,
                                       latency_ms=10, impact_points=4, widen_points=1)
    outcome = execution_studies.replay(config, trade, limits, ticks())
    assert [(f["sequence"], f["quantity"]) for f in outcome["fills"]] == [(2, 1000), (3, 2000), (4, 1000)]
    assert outcome["net"] == -16
    limited = execution_studies.replay(config, trade, limits, list(ticks())[:2])
    assert limited["remaining"] == 3000 and limited["net"] is None and limited["delta"] is None


def test_reproduce_v1_and_v2_at_original_cutoff(tape, client):
    key = finish(tape, client)
    original = review(client, key)
    params = {"run": key, "chain": original["sessions"][0]["receipt"]["chain"],
              "seq": original["trades"][0]["seq"]}
    path = "/api/paper/execution-studies"
    v1 = post(client, path, params | {"impact_points": 0})
    assert v1["model"] == "FORWARD_EXIT_V1" and "impact_points" not in v1["scenario"]
    v2 = post(client, path, params | {"latency_ms": 1})
    assert v2["model"] == "FORWARD_EXIT_V2" and v2["report"]["status"] == "UNPRICED"
    for study in (v1, v2):
        assert client.get(path + "/" + study["digest"]).json() == study
    assert original == review(client, key)


def test_saved_gap_presets_are_independent_and_evaluable(client):
    url = "/api/strategies/v1"
    options = client.get(url + "/templates?include_retests=true").json()
    for direction in ("LONG", "SHORT"):
        key = "gap-retest-" + direction.lower()
        preset = next(item for item in options if item["id"] == key)["definition"]
        assert preset["trade_intent"]["direction"] == direction
        assert preset["instruments"]["primary"]["source"] == "DUKASCOPY_SAVED"
        assert preset["status"] == "READY_FOR_EVALUATION"
        assert client.post(url, json=preset).status_code == 201
    assert all(not item["id"].startswith("gap-retest-") for item in client.get(url + "/templates").json())
