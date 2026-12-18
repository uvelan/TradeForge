"""Release evidence must be local, deterministic, chronological and sensitive to mismatches."""
from copy import deepcopy

from fastapi import HTTPException
import pytest

from research_backend.app import parity_builder, parity_cash, parity_daily, strategy_parity as report
from research_backend.app.markets import daily_engine


def test_full_casebook_reproduces_both_paths():
    rows = report.build()
    assert report.encode(rows) == report.INDEX.read_text(encoding="utf-8")
    package = report.report()
    assert package["order_authority"] is False and package["mode"] == "SYNTHETIC"
    assert package["items"] == rows
    assert len({row["ref"] for row in rows}) == 21
    assert all(row["history"] == row["stream"] for row in rows)
    assert sum(row["case"]=="No transition" and row["history"]["decision"]=="WAIT" for row in rows)==4
    assert {"crt/ny-intrabar","crt/phase7","midnight/external","forward/mt5-gap"} <= {r["ref"] for r in rows}


def test_same_direction_different_reason_fails(monkeypatch):
    rows = parity_builder.verify()
    rows[0]["history"]["reason"] = "STALE"
    monkeypatch.setattr(parity_builder,"verify",lambda:rows)
    with pytest.raises(ValueError,match="Replay mismatch"):
        report.build()


def test_modified_or_stale_package_is_not_a_match(tmp_path,monkeypatch):
    raw = report.INDEX.read_text(encoding="utf-8")
    path = tmp_path/"report.jsonl"
    monkeypatch.setattr(report,"INDEX",path)
    path.write_text(raw.replace('"BUY"','"SELL"',1),encoding="utf-8")
    with pytest.raises(HTTPException,match="out of date"):
        report.report()
    path.write_text(raw,encoding="utf-8")
    monkeypatch.setattr(report,"implementation",lambda:"0"*64)
    with pytest.raises(HTTPException,match="out of date"):
        report.report()


def test_market_entry_requires_strictly_later_price():
    rows = {r["case"]:r["history"] for r in parity_builder.verify()}
    fill = rows["Published retest"]
    assert fill["price"] == 104321 and fill["fill_ms"] == fill["decision_ms"]+1
    assert rows["Same batch only"]["price"] is None and rows["No retest"]["decision"] == "WAIT"
    assert rows["Spread withdrawal"]["reason"] == "Spread cap exceeded"
    raw,start,cut,known,quotes = parity_builder.scenario()
    changed = deepcopy(quotes)
    changed[-1]["ask"] += 1
    projected = parity_builder.compare(raw,start,cut,known,changed,case="later",ref="forward/mt5-gap")
    assert projected["history"] == projected["stream"] == dict(fill,price=fill["price"]+1)
    with pytest.raises(ValueError):
        parity_builder.compare(raw,start,cut,known-1,quotes,case="before",ref="forward/mt5-gap")


@pytest.mark.parametrize("signal",["VWAP","TREND","RANGE"])
def test_cash_latency_depth_and_missing_peer(signal):
    def pair(**kw):
        row = parity_cash.compare("BSE","ACME",*parity_cash.scenario(signal,**kw),case="cash")
        assert row["history"] == row["stream"]
        return row["history"]
    book = pair()
    assert book["price"]==10216 and book["fill_ms"]-book["decision_ms"]==295
    assert pair(depth=True)["blocked"]==["DEPTH","BUDGET"]
    assert pair(peer=True)["reason"]=="MISSING_PEER"
    assert pair(flat=True)["decision"]=="WAIT"
    rules,opening,quotes = parity_cash.scenario(signal)
    with pytest.raises(ValueError,match="Missing opening"):
        parity_cash.compare("BSE","ACME",rules,opening,quotes[1:],case="incomplete")


@pytest.mark.parametrize("method",["SMA","BREAKOUT"])
def test_unseen_next_close_cannot_change_daily_open(method):
    rules = daily_engine.Rules(method=method)
    bars = parity_daily.fixture("INDIA",rules)
    def compare():
        row = parity_daily.compare("INDIA",rules,bars,case="test")
        assert row["history"] == row["stream"]
        return row["history"]
    before = compare()
    assert before["price"] == 10700 and before["decision"]=="BUY"
    bars[-1].update(high=250,close=220)
    assert compare() == before
    bars[-1]["date"] = bars[-2]["date"]
    with pytest.raises(ValueError):
        compare()
