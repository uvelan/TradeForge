"""Synthetic, ordered MT5 quotes only."""
import json

import numpy as np
import pytest

from scripts import ai_rejected_watch as watch


def tape(*rows):
    return tuple(np.asarray(x,dtype=np.int64) for x in zip(*rows))


def setup(side="BUY"):
    return dict(side=side, symbol="EURUSD", signal_ms=1000)


def test_first_eligible_and_same_time_first_touch_is_final():
    quotes = tape((1249,99500,99503),(1250,99996,99999),(1250,100300,100303),(1250,99899,99902))
    row = watch.advance(setup(),quotes)
    assert (row["entry"],row["entry_ms"],row["tp"],row["sl"]) == (100000,1250,100300,99900)
    assert (row["outcome"],row["exit"],row["net_cents"]) == ("TP",100299,291)
    assert watch.advance(row,quotes) == row


def test_replay_does_not_substitute_a_late_entry():
    assert watch.advance(setup(),tape((30999,99996,99999)))["entry_ms"] == 30999
    with pytest.raises(ValueError,match="Original executable quote unavailable"):
        watch.advance(setup(),tape((1249,99996,99999),(31000,99996,99999)))


def test_sell_uses_ask_and_gap_through_stop():
    row = watch.advance(setup("SELL"),tape((1250,100001,100004),(1600,99699,99702)))
    assert row["outcome"] == "OPEN" and row["net_cents"] == 294
    row = watch.advance(row,tape((1600,99699,99702),(1601,100097,100103),(1700,99688,99690)))
    assert (row["outcome"],row["exit"],row["net_cents"]) == ("SL",100104,-112)


def test_reconnect_requires_overlap_and_catches_intermediate_stop():
    quotes = tape((1250,99996,99999),(1300,100001,100004),(1300,100000,100003))
    row = json.loads(json.dumps(watch.advance(setup(),quotes)))
    assert watch.advance(row,quotes) == row
    with pytest.raises(ValueError,match="overlap"):
        watch.advance(row,tape((1400,99900,99903)))
    fresh = tape((1300,100001,100004),(1300,100000,100003),(1300,99900,99903),(99999,100300,100303))
    result = watch.advance(row,fresh)
    assert (result["outcome"],result["mark_ms"],result["net_cents"]) == ("SL",1300,-109)


def test_marked_paper_pnl_keeps_stale_mark_unknown():
    state = dict(positions={},episodes=[dict(native_net=-110)])
    book = dict(books={arm:dict(state=state) for arm in watch.ARMS})
    state["positions"]["one"] = dict(side=-1,item=dict(symbol="EURUSD"),lots=[[100000,1000]],
                                     opened_ms=1000,net=-4,unpriced=False)
    quotes = dict(EURUSD=(1500,99970,99975))
    rows = watch.paper_rows(book,quotes,1600)
    assert len(rows)==6 and all(r["net_cents"] == -89 for r in rows)
    assert watch.paper_rows(book,quotes,20000)[0]["net_cents"] is None


def veto_book():
    lane = dict(quantity=1000,slip_ticks=1,fee_cents_per_lot=350,stop_ticks=100,target_ticks=300)
    book = dict(order_authority=False,diagnostic_only=True,started_ms=0,review_start_ms=2,
                config=dict(lanes=[lane],latency_ms=250),books=dict.fromkeys(watch.ARMS),
                reviews={str(i):dict(at=i,facts=dict(symbol="EURUSD",side="SELL",close_ms=0),
                                ml=dict(verdict="SKIP",reason="BELOW_CUTOFF",finished_ms=i+1,score=0,cutoff=1),
                                **{k:dict(verdict="SKIP",reason="CONFLICT",finished_ms=i+1)
                                   for k in ("gemma","bonsai")}) for i in reversed(range(15))})
    return book


def test_pinned_eight_exclude_old_votes_and_future_signals():
    book = veto_book()
    book["reviews"]["3"]["bonsai"]["verdict"]="PASS"
    assert [r["signal_ms"] for r in watch.cohort(book)] == [2,4,5,6,7,8,9,10]
    book["order_authority"]=True
    with pytest.raises(ValueError):
        watch.cohort(book)


@pytest.mark.parametrize("name,fields", [
    ("ml",dict(reason="NO_FEATURES")), ("ml",dict(score=float("nan"))),
    ("ml",dict(reason="RISK_FILTER",missing_features=1)), ("ml",dict(reason="RISK_FILTER")),
    ("gemma",dict(error="RuntimeError")), ("bonsai",dict(reason="UNAVAILABLE")),
    ("gemma",dict(reason="MISSING_CONTEXT")), ("bonsai",dict(reason="EXPIRED")),
    ("gemma",dict(finished_ms=60000)), ("ml",dict(finished_ms=1)),
])
def test_unverified_votes_are_not_vetoes(name, fields):
    book = veto_book()
    book["reviews"]["2"][name].update(fields)
    assert watch.cohort(book)[0]["signal_ms"] == 3


def test_replaced_session_or_setup_stops_replay():
    book = veto_book()
    selected = watch.cohort(book)
    with pytest.raises(watch.CohortChanged):
        watch.verify_cohort(book, 1, selected)
    book["reviews"]["replacement"] = book["reviews"].pop("2")
    with pytest.raises(watch.CohortChanged):
        watch.verify_cohort(book, 0, selected)


def test_watch_panel_expires_and_only_projects_paper_fields(monkeypatch,tmp_path):
    from research_backend.app import agent_live_ai,config
    monkeypatch.setattr(config,"MARKET_DIR",tmp_path)
    path=tmp_path/"ai-data"/"fx-comparison"/"rejected-panel.json"
    entry=watch.advance(setup(),tape((1250,99996,99999)))
    data=dict(status="MONITORING",updated_ms=1500,diagnostic_only=True,order_authority=False,
              rows=[dict(entry,private="secret")]*8,open=8,sl=0,tp=0,net_cents=-64,
              liquidation_cents=-104,realized_cents=0,paper_ms=1400,paper_status="MONITORING",
              paper=[dict(arm=k,open=0,closed=0,realized_cents=0,floating_cents=0,net_cents=0)
                     for k in watch.ARMS])
    watch.save(path,data)
    assert agent_live_ai.rejected_panel(32000)["status"]=="STALE"
    assert "secret" not in json.dumps(agent_live_ai.rejected_panel(1600))
    watch.save(path,dict(data,status="PAUSED"))
    paused = agent_live_ai.rejected_panel(32000)
    assert paused["status"] == "PAUSED" and paused["updated_ms"] == 1500
    assert paused["paper_status"] == "STALE"
    assert agent_live_ai.rejected_panel(1400)["status"] == "STALE"
    watch.save(path,dict(data,order_authority=True))
    assert agent_live_ai.rejected_panel(1600) is None


def test_watch_panel_rejects_non_strict_top_level_types(monkeypatch, tmp_path):
    from research_backend.app import agent_live_ai, config
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path)
    path = tmp_path/"ai-data"/"fx-comparison"/"rejected-panel.json"
    entry = watch.advance(setup(), tape((1250, 99996, 99999)))
    base = dict(status="MONITORING", updated_ms=1500, diagnostic_only=True, order_authority=False,
                rows=[entry]*8, open=8, sl=0, tp=0, net_cents=-64,
                liquidation_cents=-104, realized_cents=0, paper_ms=1400, paper_status="MONITORING",
                paper=[dict(arm=k, open=0, closed=0, realized_cents=0, floating_cents=0, net_cents=0)
                       for k in watch.ARMS])
    watch.save(path, base)
    assert agent_live_ai.rejected_panel(1600) is not None
    for field in ("updated_ms", "paper_ms", "tp", "sl", "open",
                  "realized_cents", "net_cents", "liquidation_cents"):
        for bad in (True, float(base[field]), str(base[field])):
            watch.save(path, dict(base, **{field: bad}))
            assert agent_live_ai.rejected_panel(1600) is None
    for field in ("status", "paper_status"):
        watch.save(path, dict(base, **{field: 123}))
        assert agent_live_ai.rejected_panel(1600) is None
    for field, bad_values in (
        ("diagnostic_only", (1, "true", None)),
        ("order_authority", (0, "false", None)),
    ):
        for bad in bad_values:
            watch.save(path, dict(base, **{field: bad}))
            assert agent_live_ai.rejected_panel(1600) is None
