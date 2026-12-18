"""Phase 7 must arm only with known H1, M5 and same-feed SMT evidence."""
import csv
from dataclasses import replace
from datetime import date
import gzip
import json

import numpy as np
import pytest

from research_backend.app import crt_phase7 as model, three_candle_backtest as engine
from research_backend.app.midnight_market import Bar


DAY = date(2026, 12, 15)
OPEN, CLOSE = model.bounds(DAY, "NY AM")
ARM = OPEN + 3600


def example():
    hours = [Bar(OPEN+(i-14)*3600, 130, 160, 90, 130, 12) for i in range(15)]
    hours[9] = replace(hours[9], l=80, h=170)
    five = [Bar(OPEN+(i-12)*300, 112, 115, 110, 112, 1) for i in range(24)]
    five[6] = replace(five[6], h=150)
    five[9] = replace(five[9], h=120)
    five[12] = Bar(OPEN, 112, 113, 100, 105, 1)
    five[13] = Bar(OPEN+300, 105, 129, 104, 125, 1)
    for i in range(14, 24):
        five[i] = Bar(five[i].t, 125, 128, 122, 125, 1)
    peer = five.copy()
    peer[12] = replace(peer[12], l=70)
    hours[13:] = [model.aggregate(five[:12]), model.aggregate(five[12:])]
    quotes = np.array([[ARM*1000, 119, 120], [ARM*1000+1, 119, 120], [ARM*1000+2, 163, 164]])
    return dict(day=DAY, previous=Bar(OPEN-38*3600, 120, 185, 85, 120, 1),
                hours=hours, paired_hours=hours.copy(), five=five, paired_five=peer,
                quotes=quotes, gap=None)


def mirror(bar):
    return Bar(bar.t, 300-bar.o, 300-bar.l, 300-bar.h, 300-bar.c, bar.v)


@pytest.mark.parametrize("short", [False, True])
def test_intra_hour_shift_waits_for_reclaim_and_uses_executable_side(short):
    inputs = example()
    if short:
        for k in ("hours", "paired_hours", "five", "paired_five"):
            inputs[k] = list(map(mirror, inputs[k]))
        inputs["previous"] = mirror(inputs["previous"])
        q = inputs["quotes"]
        q[:,1:] = 300-q[:,[2,1]]
    result = model.attempt(**inputs)
    assert result["trigger"] == "MSS" and result["status"] == "target"
    assert result["confirmed"] == OPEN+600 and result["armed"] == ARM
    assert result["smt"]["event"]["confirmed_at"] < result["confirmed"]
    assert result["fill_ms"] == ARM*1000+1 and result["r"] == 2
    assert (result["entry"], result["stop"], result["target"]) == (
        (180,201,138) if short else (120,99,162))


def test_missing_peer_late_divergence_and_undercut_fail_closed():
    case = example()
    assert model.attempt(**dict(case, paired_five=[]))["status"] == "data_gap"
    assert model.attempt(**dict(case, previous=None))["status"] == "missing_previous_day"
    assert "armed" not in model.attempt(**dict(case, paired_five=case["five"]))
    late = case["five"].copy()
    late[13] = replace(late[13], l=70)
    assert "armed" not in model.attempt(**dict(case, paired_five=late))
    case["hours"][9] = replace(case["hours"][9], l=90)
    assert "armed" not in model.attempt(**case)


def test_later_peer_quotes_do_not_rewrite_an_order_and_ny_close_expires_it():
    case = example()
    expected = model.attempt(**case)
    case["paired_five"].append(Bar(ARM, 120, 190, 50, 140, 1))
    assert model.attempt(**case) == expected
    case["quotes"] = np.array([[CLOSE*1000, 119, 120]])
    assert model.attempt(**case)["status"] == "expired"
    case["quotes"] = np.array([[ARM*1000+1, 119, 120]])
    case["gap"] = ARM*1000+300001
    assert model.attempt(**case)["status"] == "unresolved_fill"


def test_cisd_without_internal_swing():
    prior = [Bar(0,100,115,98,110,1), Bar(300,110,111,100,101,1)]
    assert model.shift(prior, Bar(600,101,120,100,115,1), 1) == ("CISD",110,300)


def test_divergence_must_still_hold_at_h1_close():
    case = example()
    # Primary takes the pre-NY low. Its peer initially holds above 80.
    case["hours"] = [replace(b, l=105 if i==9 else 110) if i<13 else b
                     for i, b in enumerate(case["hours"])]
    case["previous"] = replace(case["previous"], l=108)
    case["paired_five"] = case["five"].copy()
    assert model.attempt(**case)["smt"]["event"]["leader"] == "primary"
    # Peer catches up after the M5 break but before H1 closes.
    case["paired_five"][20] = replace(case["paired_five"][20], l=70)
    assert "armed" not in model.attempt(**case)


def test_report_keeps_phase7_and_rejects_mixed_evidence_before_writing(tmp_path, monkeypatch):
    from scripts import crt_pair_study as batch

    monkeypatch.setattr(batch, "PAIRS", ("EURUSD", "GBPUSD"))
    monkeypatch.setattr(batch, "FEEDS", {"mt5":"MetaQuotes"})
    folder = tmp_path/"evidence"
    folder.mkdir()

    def write(pair, include=True, peer_digest=None):
        inputs = dict(symbol=pair, start=DAY, end=DAY)
        data = {}
        for phase, options in batch.SPECS.items():
            req = engine.Study(**inputs, phase2=True, **options)
            data[phase] = dict(request=req.model_dump(mode="json"), feed=engine.DEMO,
                               manifest_sha256=pair, cases=[])
        if include:
            req = engine.CostStudy(**inputs)
            peer = batch.PEERS[pair]
            data["P7"] = dict(request=req.model_dump(mode="json"), feed=engine.DEMO,
                              manifest_sha256=pair, peer=peer, peer_manifest_sha256=peer_digest or peer,
                              cases=[model.attempt(**example())])
        path = folder/f"MetaQuotes-{pair}.json.gz"
        path.write_bytes(gzip.compress(json.dumps(data).encode()))

    write("EURUSD")
    write("GBPUSD")
    batch.report(folder)
    with (tmp_path/"summary.csv").open(encoding="utf-8-sig") as f:
        totals = {r["strategy"]:r["net_r"] for r in csv.DictReader(f) if r["pair"]=="All"}
    assert float(totals["Combined"]) == float(totals["P7"]) == 4
    original = {p:p.read_bytes() for p in tmp_path.glob("*.csv")}
    batch.report(folder, phase7=True)
    write("GBPUSD", peer_digest="different")
    with pytest.raises(ValueError, match="peer history"):
        batch.report(folder)
    write("GBPUSD", include=False)
    with pytest.raises(ValueError, match="Inconsistent phases"):
        batch.report(folder)
    write("EURUSD", include=False)
    with pytest.raises(ValueError, match="Inconsistent phases"):
        batch.report(folder, phase7=True)
    assert {p:p.read_bytes() for p in original} == original


def test_phase7_api_pairs_same_feed_and_deducts_cost(client, monkeypatch):
    data = example()
    seen = []

    def source(req):
        seen.append((req.broker, req.symbol))
        return req.symbol, engine.EXNESS, {}, req.symbol+"-digest"

    monkeypatch.setattr(engine, "source", source)
    t = OPEN-14*3600
    def quotes(peer):
        rows = []
        for h in data["hours"][:13]:
            for i in range(12):
                p = {1:h.l, 2:h.h}.get(i,h.o)
                rows.append([(h.t+i*300)*1000, p, p+1])
        for bar in data["paired_five" if peer else "five"]:
            for i, p in enumerate([bar.o,bar.l,bar.h,bar.c]):
                rows.append([bar.t*1000+i,p,p+1])
        return np.vstack([rows, data["quotes"]])

    def sessions(root, *args):
        if root == "EURUSD":
            yield DAY-engine.DAY, t-86400, np.array([[s*1000,85,86] for s in range(t-86400,t,300)])
        yield DAY, t, quotes(root=="GBPUSD")

    monkeypatch.setattr(engine, "sessions", sessions)
    req = dict(broker="exness", symbol="EURUSD", start=str(DAY), end=str(DAY), extra_cost_points=5)
    url = "/api/three-candle-crt/phase7"
    response = client.post(url, json=req)
    assert response.status_code == 200, response.text
    assert seen == [("exness","EURUSD"), ("exness","GBPUSD")]
    result = response.json()
    assert result["summary"]["net_r"] == pytest.approx(2-5/21)
    assert result["cases"][0]["gross_points"] == 42
    # The configurable comparison shares the same archives and original benchmark.
    compare = client.post("/api/three-candle-crt/ny-reversal", json=dict(req, first_hour=7,
                          smt_reference="session", require_daily=True, use_fvg=False))
    assert compare.status_code == 200, compare.text
    assert compare.json()["reference"] == result
    for row in compare.json()["variants"].values():
        assert row["summary"]["net_r"] == pytest.approx(2-5/21)
        assert row["cases"][0]["armed_ms"] == ARM*1000
    assert client.post(url, json=dict(req, extra_cost_points=-1)).status_code == 422

    # An outage after arming should leave an auditable order even on a one-day run.
    data["quotes"] = np.array([[ARM*1000+1, 126, 127]])
    interrupted = client.post(url, json=req)
    assert interrupted.status_code == 200
    attempt = interrupted.json()["cases"][0]
    assert attempt["status"] == "data_gap" and attempt["armed"] == ARM and "fill_ms" not in attempt
    monkeypatch.setattr(engine, "sessions", lambda root, *args:
                        sessions(root, *args) if root=="EURUSD" else iter(()))
    missing = client.post(url, json=req)
    assert missing.status_code == 422 and "GBPUSD" in missing.text
