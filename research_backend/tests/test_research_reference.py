import json
from pathlib import Path

import pytest

from research_backend.app.markets import research_lab as lab

CASES = json.loads(Path(__file__).with_name("research_cases.json").read_text())
PRICE = [c for c in CASES if c["kind"] == "price"]
SETTLE = [c for c in CASES if c["kind"] == "settle"]



def _bars(case):
    base, step = case["base_ms"], case["step_ms"]
    out = []
    for i in range(case["count"]):
        c = 10000 + i * 10
        vol = case["exit_vol"] if i == case["exit_idx"] else 100
        out.append([base + i * step, c - 1, c + 1, c - 2, c, vol])
    return out


@pytest.mark.parametrize("c", PRICE, ids=lambda c: c["name"])
def test_price_trade(c):
    res = lab.price_trade("NSE", c["side"], c["qty"], c["open"], c["close"], c["bp"])
    assert res["gross"] == c["gross"]
    assert res["slippage"] == c["slippage"]
    assert isinstance(res["fees"], dict)
    assert res["net"] == res["gross"] - res["slippage"] - sum(res["fees"].values())


@pytest.mark.parametrize("c", SETTLE, ids=lambda c: c["name"])
def test_settle(c):
    study = lab.Study(
        venue="NSE",
        provider="YAHOO",
        symbols=["TEST"],
        start="2025-01-07",
        end="2025-01-07",
    )
    row = {"offset": c["offset"], "signal": {"side": "BUY"}, "reason": None}
    lab.settle(row, _bars(c), study)
    assert row["reason"] == c["reason"]
    if c["reason"] is None:
        t = row["trade"]
        # Minute records are stamped at open. Both executions occur at close.
        assert t["entry_ms"] == c["base_ms"] + (c["offset"] + 1) * c["step_ms"]
        assert t["exit_ms"] - t["entry_ms"] == 15 * c["step_ms"]
        assert t["entry_ms"] == c["entry_ms"]
        assert t["exit_ms"] == c["exit_ms"]
        assert t["entry"] == c["entry"]
        assert t["exit"] == c["exit"]
    else:
        assert "trade" not in row
