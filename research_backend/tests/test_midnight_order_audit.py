"""Regression checks for historical attribution, quote timing and P&L."""
from datetime import date
from hashlib import sha256
import csv
import json

import numpy as np
import pytest

from research_backend.app.midnight_market import stamp
from research_backend.app.strategy_midnight import rules_for
from scripts import midnight_forward_report as report
from scripts.midnight_learning import canonical
from scripts.midnight_order_audit import audit

DAY = date(2024, 6, 3)
WHEN = stamp(DAY, 3)
RULES = rules_for("adaptive")


def test_spread_export_preserves_origin_without_double_counting(tmp_path,monkeypatch):
    from scripts.midnight_cohort import identity
    monkeypatch.setattr(report,"FEEDS",["exness"])
    doc=dict(first_session="2026-12-17",registered="2026-12-17T02:00:00+00:00",
             feeds={"exness":{"end":"2026-12-16","run":"p"}},pairs=["AUDUSD"],code=report.code_hash())
    (tmp_path/"registration.json").write_text(canonical(doc))
    (tmp_path/"spread.json").write_text(canonical(dict(primary=doc,code=identity())))
    f=tmp_path/"exness"
    f.mkdir()
    case=dict(case="c",decision=WHEN,state="unfilled",net_r=None,reason="STALE_QUOTE",plan={},
              execution=[dict(state="order")])
    base=dict(symbol="AUDUSD",day=str(DAY),complete=True)
    raw=canonical(dict(base,execution=[],forward=[dict(case,discovery="box_break")])).encode()
    (f/"historical.jsonl").write_bytes(raw)
    (f/"receipt.json").write_text(canonical(dict(pin="p",sha256=sha256(raw).hexdigest(),
        registration=sha256(canonical(doc).encode()).hexdigest())))
    overlay=canonical(dict(base,spread=[case])).encode()
    (f/"spread.jsonl").write_bytes(overlay)
    (f/"spread.sha256").write_text(sha256(overlay).hexdigest())
    report.report(tmp_path)
    with (tmp_path/"changes.csv").open() as changes:
        assert [(r["policy"],r["discovery"]) for r in csv.DictReader(changes)]==[
            ("forward","box_break"),("spread","box_break")]
    with (tmp_path/"summary.csv").open() as summary:
        control,primary,alternative=csv.DictReader(summary)
        assert primary["fill_pct"]==alternative["fill_pct"]=="0.0"
        assert primary["win_pct"]==control["fill_pct"]==""
        assert primary["orders"]=="1" and primary["filled"]=="0"


@pytest.mark.parametrize("direction",["long","short"])
def test_late_cross_cannot_fill_stale_order(direction):
    t=WHEN*1000
    bid=104 if direction=="long" else 95
    px=96 if direction=="long" else 101
    # No early cross. A quote exactly 5000ms later is valid and resets the timer.
    ticks=np.array([[t,bid,bid+2],[t+5000,bid,bid+2],[t+10002,px,px+2],[stamp(DAY,5)*1000,px,px+2]])
    case=dict(side=direction,decision=WHEN,plan=dict(entry=100,stop=80 if direction=="long" else 120,
              target=140 if direction=="long" else 60,risk=20),net_r=None,
              execution=[dict(ms=t+1,state="order"),dict(ms=t+10001,last_quote_ms=t+5000,
                  max_age_ms=5000,state="unfilled",reason="STALE_QUOTE")])
    result=audit(case,ticks,DAY,RULES)
    assert result["touch_status"]=="after_cancel" and result["gap_ms"]==5002
    case["execution"][-1]["ms"]-=1
    with pytest.raises(ValueError,match="cancellation mismatch"):
        audit(case,ticks,DAY,RULES)


def test_75_percent_is_cancellation_even_without_a_target_hit():
    t=WHEN*1000
    ticks=np.array([[t,105,107],[t+3,130,132],[t+5,105,107],[stamp(DAY,5)*1000,100,102]])
    c=dict(side="long",decision=WHEN,plan=dict(entry=100,stop=80,target=140,risk=20),net_r=None,
           execution=[dict(ms=t+1,state="order"),dict(ms=t+3,state="unfilled",reason="EXHAUSTED_TARGET")])
    result=audit(c,ticks,DAY,RULES)
    assert result["progress_at_cancel_pct"]==75 and result["touch_status"]=="never"

def test_exit_uses_bid_after_closed_gap_not_intrabar_wick():
    t=WHEN*1000
    # The long gap starts above the first candle high (90). A wick below it
    # is harmless until the completed M3 close. Sell on the next bid (88).
    ticks=np.array([[t-540000,90,91],[t,103,105],[t+1,98,100],
                    [t+40000,89,91],[t+80000,104,106],[t+120000,95,97],
                    [t+179999,89,91],[t+180001,88,90],[stamp(DAY,5)*1000,100,102]])
    c=dict(side="long",decision=WHEN,plan=dict(entry=100,stop=80,target=140,risk=20),net_r=-0.6,
           execution=[dict(ms=t+1,state="order"),
                      dict(ms=t+1,state="filled",quote=dict(row=2),side="ask",price=100),
                      dict(ms=t+180001,state="closed",quote=dict(row=7),price=88,
                           side="bid",reason="THESIS_EXIT")])
    r=audit(c,ticks,DAY,RULES)
    assert r["exit_trigger"]=="gap" and r["favorable_r"]==0.2
    c["net_r"]=0.6
    with pytest.raises(ValueError,match="realized R mismatch"):
        audit(c,ticks,DAY,RULES)


def test_origin_must_match_decision_and_plan():
    original=dict(case="c",decision=WHEN,discovery="box_break",plan={"entry":90})
    with pytest.raises(ValueError,match="provenance"):
        report.restore_origins([original],[dict(original,plan={"entry":91})])
    with pytest.raises(ValueError,match="case drift"):
        report.restore_origins([original],[dict(original,case="different")])
