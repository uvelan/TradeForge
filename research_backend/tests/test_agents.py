"""A real worker sequence on a disposable, fenced paper stream."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_paper_runtime import isolated, prepare, refresh
from research_backend.app import agent_rank, candidate_trials, db, paper_desk, shadow_review
from research_backend.app.markets import routes
from research_backend.app.markets import history
from research_backend.app.markets.contracts import Session
from research_backend.app import agent_charges, agent_entries, agent_pairs, agent_replay

ROOT = "/api/markets/agents"


def test_replay_day_rolls_over_at_midnight_in_the_selected_market(monkeypatch):
    from datetime import UTC, datetime, timedelta

    import pytest
    from fastapi import HTTPException
    from research_backend.app import agents

    midnight_ist = datetime(2026, 12, 24, 18, 30, tzinfo=UTC)
    day = midnight_ist.date()
    now = midnight_ist - timedelta(milliseconds=1)

    class Clock:
        @staticmethod
        def now(zone):
            return now.astimezone(zone)

    monkeypatch.setattr(agents, "datetime", Clock)
    for scope in ("NSE", "BSE", "INDIA"):
        with pytest.raises(HTTPException, match="previous trading day"):
            agents._check_replay_day(day, scope)
    now = midnight_ist
    for scope in ("NSE", "BSE", "INDIA"):
        agents._check_replay_day(day, scope)
    for scope in ("FX", "ALL", None):
        with pytest.raises(HTTPException, match="previous trading day"):
            agents._check_replay_day(day, scope)
    now += timedelta(hours=5, minutes=30)
    agents._check_replay_day(day, "FX")


def test_cap_applies_to_best_distinct_listings_in_selected_scope(monkeypatch):
    import sqlite3
    day='2025-01-10'
    from contextlib import closing
    with closing(sqlite3.connect(':memory:')) as conn, monkeypatch.context() as patch:
        conn.row_factory=sqlite3.Row
        conn.execute('create table market_hours(id,venue,symbol,day,provider,basis,count,created)')
        conn.execute('create table cash_revision(id,blocked)')
        conn.executemany('insert into market_hours values(?,?,?,?,?,?,?,?)',
                         [(i,'NSE','RELIANCE',day,'UPSTOX','TRADE',100+i,i) for i in range(105)]
                         +[(200,'FX','EURUSD',day,'MT5','BID',10,1)])
        patch.setattr(db,'rows',lambda sql,args:[dict(r) for r in conn.execute(sql,args)])
        patch.setattr(history,'read',lambda key:dict(conn.execute(
            'select * from market_hours where id=?',(key,)).fetchone()))
        patch.setattr(agent_replay,'evaluate',lambda session,**_:session)
        all_rows=agent_replay.replay(day)
        assert not all_rows['truncated']
        assert [s['id'] for s in all_rows['sessions']]==[104,200]
        result=agent_replay.replay(day,scope='FX')
        assert not result['truncated'] and [s['id'] for s in result['sessions']]==[200]


def test_replay_private_closed_day_and_verified_capture(monkeypatch):
    api = client()
    path = ROOT+"/replay?day=2025-01-10"
    assert api.get(path, headers={"host": "example.org"}).status_code == 403
    assert api.get(ROOT+"/replay?day=2099-01-10").status_code == 422
    spec = Session(venue="FX", symbol="EURUSD", day="2025-01-10")
    start = int(spec.bounds[0].timestamp()*1000)
    bars = [[start+i*60000, p, p+2, p-1, p+1, 1] for i, p in enumerate(range(100000, 100090, 10))]
    history.publish(spec, "MT5", "BID", "test", bars[:5], start+5*60000)
    best = history.publish(spec, "MT5", "BID", "test", bars, start+9*60000)
    result = api.get(path).json()
    assert result["order_authority"] is False
    row, = result["sessions"]
    assert row["id"] == best["id"] and row["checks"] == 7
    assert row["signals"][0]["side"] == "BUY"
    assert row["signals"][0]["opening"] == bars[3][1]
    assert row["signals"][0]["closing"] == bars[7][4]
    assert row["m15_m1"]["checks"] == 0 and "d1_h1" not in row
    assert "required" not in row["m15_m1"]
    assert api.get(path+"&agreement=true").json()["sessions"][0]["m15_m1"]["required"] == 4
    monkeypatch.setattr(history, "digest", lambda _: "0"*64)
    assert api.get(path).status_code == 409


def test_pair_comparison_uses_only_closed_windows_and_does_not_bridge_gaps(monkeypatch):
    m = 60000
    start = 225*m
    bars = [[start+i*m,10000+20*i,10020+20*i,10000+20*i,10020+20*i,1] for i in range(375)]
    s = dict(id="fixture", bars=bars, start=start, end=start+375*m, venue="NSE", scale=100)
    prior = dict(s, bars=[[t-1440*m,o-10,h-10,l-10,c-10,v] for t,o,h,l,c,v in bars],
                 start=start-1440*m, end=s["end"]-1440*m)
    monkeypatch.setattr(agent_pairs,"_context",lambda _: (prior,{"day":(1,9000,1,5000),"week":(1,9000,1,5000)}))
    def run():
        return agent_pairs.compare(s, 1, 10000000, 0)
    result = run()
    assert [result[k]["checks"] for k,_,_ in agent_pairs.PAIRS] == [361,64,10,6,1]
    first = result["h1_m5"]["signals"][0]
    assert first["at"] == start+60*m and first["opening"] == bars[60][1]
    assert first["closing"] == bars[74][4] and first["pair"]["bias_close"] == bars[59][4]
    assert result["w1_h4"]["signals"][0]["at"] == start+240*m
    s["bars"] = bars[:60]
    assert run()["h1_m5"]["signals"][0]["pair"] == first["pair"]
    s["bars"] = bars[:13]+bars[14:]
    gap = run()
    assert gap["h1_m5"]["signals"][0]["at"] == start+120*m
    assert gap["w1_h4"]["checks"] == gap["h4_m15"]["checks"] == 0


def test_agreement_filters_before_scheduling_and_ignores_unclosed_candles(monkeypatch):
    m = 60000
    bars = [[i*m,10000+20*i,10020+20*i,10000+20*i,10020+20*i,1] for i in range(100)]
    session = dict(id="fixture", venue="FX", scale=100000, bars=bars, start=0, end=100*m)
    daily = {"day":(100,200,90,150),"week":(100,300,90,220)}
    monkeypatch.setattr(agent_pairs, "_context", lambda _: (None, daily))
    def run():
        return agent_pairs.compare(session, 1000, 10000000, 0, agreement=True)["m15_m1"]
    first = run()["signals"][0]
    assert first["at"] == 60*m and first["pair"]["support"] == ["M15","H1","D1","W1"]
    assert run()["rejected"]["agreement"] == 45
    session["bars"] = bars[:60]
    assert run()["signals"][0]["pair"] == first["pair"]
    daily["day"] = (100,200,90,100)
    assert not run()["signals"]
    session.update(venue="NSE", scale=100)
    assert run()["signals"][0]["pair"]["support"] == ["M15","H1","W1"]
    session["bars"] = bars[:10]+bars[11:60]
    assert not run()["signals"]
    assert agent_pairs._support({15:{},60:{},240:{}},{"day":(4,5,1,2)},0,60*m,-1) == ["D1"]


def test_combined_entries_share_symbol_lock_cooldown_loss_pause_and_charge_once():
    from collections import Counter
    m = 60000
    bars = [[i*m,10000,10015,9980,9990,1] for i in range(120)]
    rows = {v:dict(horizon=15, signals=[], rejected=Counter(), cooling=0, overlapping=0) for v in ("NSE","BSE")}
    def pick(at, pair="m15_m1", venue="NSE", side="BUY"):
        s = dict(venue=venue, bars=bars, scale=100)
        return pair, s, at-1, side, {}, rows[venue], {}
    batches = {
        1*m:[pick(1),pick(1,side="SELL")],
        5*m:[pick(5,k) for k in agent_entries.PRIORITY]+[pick(5,"w1_h4","BSE")],
        6*m:[pick(6,venue="BSE")], 21*m:[pick(21)], 35*m:[pick(35,venue="BSE")], 65*m:[pick(65)]
    }
    agent_entries._resolve(batches, dict(quantity=1, capital=100000, override=None))
    nse,bse = rows["NSE"],rows["BSE"]
    assert nse["rejected"] == {"duplicate":4,"conflict":2,"paused":1}
    assert bse["rejected"]["duplicate"] == bse["overlapping"] == nse["cooling"] == 1
    first, = nse["signals"]
    assert first["pair"]["source"] == "w1_h4" and len(first["pair"]["sources"]) == 6
    assert first["charges"] == agent_charges.india("NSE",10000,9990)
    assert bse["paused_at"] == 50*m and len(bse["signals"]) == 1


def test_combined_rules_use_only_known_prices_and_session_volume():
    m = 60000
    bars = [[i*m,100,101,99,100,5] for i in range(60)]
    session = dict(bars=bars,start=0,end=60*m)
    bars[19][2] = bars[19][4] = 102
    proof = {}
    assert agent_entries._cash(session,19,proof) is None
    assert 100 < proof["vwap"] < 102
    bars[20][4] = 5000
    assert agent_entries._cash(session,19,{}) is None
    assert agent_entries._cash(session,30,{}) == "late"
    bars[19][4] = 99
    assert agent_entries._cash(session,19,{}) == "vwap"
    bars[0][0] = -m
    assert agent_entries._cash(dict(session,bars=bars[1:]),19,{}) == "session_gap"


def test_aligned_cash_allows_bounded_continuation_and_keeps_original_pullback():
    bars = [[i*60000,p,p+1,p-1,p,10] for i,p in enumerate([96]*5+[102]*55)]
    s = dict(venue="NSE", bars=bars, start=0, end=60*60000)
    assert agent_entries._cash(s,19,{}) == "pullback"
    proof = dict(support=["M15","H1","D1"])
    assert agent_entries._assess(s,19,"BUY",proof,dict(required=3),1,{},"aligned") is None
    assert proof["range15"] == 2 and proof["vwap"] == 100.5
    bars[20][2] = 900
    assert agent_entries._cash(s,19,{},aligned=True) is None
    bars[0][5] = 500
    assert agent_entries._cash(s,19,{},aligned=True) == "vwap_extended"


def test_aligned_needs_both_recent_frames_independently_of_vote_count():
    for venue,side,required in [("NSE","BUY",3),("FX","SELL",4)]:
        for missing in ("M15","H1"):
            votes = [k for k in ("M15","H1","H4","D1","W1") if k!=missing]
            assert agent_entries._assess(dict(venue=venue),0,side,dict(support=votes),
                                         dict(required=required),1,{},"aligned") == "local_trend"


def test_forex_uses_local_clocks_and_recent_range():
    m = 60000
    def check(hour, fee, close):
        bars = [[(hour*60+i)*m,100000,100015,99985,100000,0] for i in range(15)]
        bars[-1][4] = close
        return agent_entries._forex(dict(bars=bars,scale=100000),14,dict(estimate=fee),
                                     "BUY",1000,{bars[-1][0]:(2,2)})
    assert check(4,11,100005) == "hours"
    assert check(14,11,100005) is None
    assert check(14,16,100005) == "quiet"
    assert check(14,11,99995) == "impulse"


def test_cash_replay_contiguous_inputs_and_nonoverlapping_outcomes():
    bars = [[i*60000, 100+i, 101+i, 100+i, 101+i, 1] for i in range(18)]
    def run(rows):
        return agent_replay.evaluate(dict(venue="NSE", symbol="INFY", provider="YAHOO",
                                          basis="TRADE", id="a"*64, missing=0, scale=100, bars=rows))
    result = run(bars)
    assert [e["at"] for e in result["signals"] if "bps" in e] == [7*60000, 12*60000]
    assert result["signals"][1]["skip"] == "Overlap"
    assert result["signals"][-2]["skip"] == "Gap or session end"
    broken = run(bars[:8]+bars[9:])
    assert broken["checks"] == 5
    assert broken["signals"][0]["skip"] == "Gap or session end"
    assert all("bps" not in e for e in broken["signals"])
    falling = [[b[0], *bars[-1-i][1:]] for i, b in enumerate(bars)]
    assert not run(falling)["signals"]


def test_paced_replay_deduplicates_before_looking_at_outcomes():
    bars = [[i*60000, 100+i, 101+i, 100+i, 101+i, 1] for i in range(50)]
    def run(rows):
        return agent_replay.evaluate(dict(venue="NSE", symbol="INFY", provider="YAHOO",
                                          basis="TRADE", id="a"*64, missing=0, scale=100, bars=rows))
    data = run(bars)
    paced = data["paced"]
    assert len(data["signals"]) == 44
    assert paced["cooldown"] == 15
    assert [e["at"] for e in paced["signals"]] == [7*60000, 27*60000, 47*60000]
    assert paced["signals"][-1]["skip"] == "Gap or session end"
    assert (paced["overlapping"], paced["cooling"]) == (11, 30)
    # The complete prefix produces the same decisions even if the final
    # observation window has no known outcome yet.
    prefix = run(bars[:27])["paced"]["signals"]
    assert [(e["side"], e["at"]) for e in prefix] == [
        (e["side"], e["at"]) for e in paced["signals"][:2]]
    assert prefix[-1]["skip"] == "Gap or session end"


def test_paced_replay_considers_matches_skipped_by_original():
    bars = [[i*60000, 100+i, 101+i, 100+i, 101+i, 1] for i in range(30)]
    candidates = [(1, "BUY"), (19, "BUY"), (21, "SELL")]
    original = agent_replay._schedule(bars, candidates, 0)
    paced = agent_replay._schedule(bars, candidates, 15)
    assert original["signals"][-1]["skip"] == "Overlap"
    assert paced["signals"][-1]["side"] == "SELL"
    assert paced["signals"][-1]["opening"] == bars[22][1]
    assert paced["signals"][-1]["bps"] < 0


def test_mtf_uses_completed_aligned_candles_and_filters_before_cooldown():
    bars = [[i*60000, 100, 101, 99, 100, 1] for i in range(65)]
    bars[29] = [29*60000, 100, 108, 99, 107, 1]
    bars[34] = [34*60000, 100, 105, 99, 104, 1]
    bars[35] = [35*60000, 104, 104, 70, 70, 1]  # forming M5 and M15 are bearish
    candidates = [(19, "BUY"), (29, "SELL"), (35, "BUY"), (36, "BUY"), (39, "BUY")]
    result = agent_replay._confirmed(bars, candidates)
    signal, = result["signals"]
    assert signal["at"] == 36*60000
    assert signal["confirmation"] == dict(m5_end=35*60000, m5_open=100, m5_close=104,
                                           m15_end=30*60000, m15_close=107, prior_edge=101)
    assert result["overlapping"] == 1
    assert result["rejected"] == dict(history=1, direction=2, breakout=0)
    prefix = agent_replay._confirmed(bars[:36], candidates[:3])
    assert prefix["signals"][0]["confirmation"] == signal["confirmation"]
    assert prefix["signals"][0]["skip"] == "Gap or session end"
    # A missing minute anywhere in the confirming history invalidates the setup.
    assert agent_replay._confirmed(bars[:4]+bars[5:], [(34, "BUY")])["rejected"]["history"] == 1


def test_mtf_sell_boundary_strict_breakout_and_neutral_candle():
    bars = [[i*60000, 100, 101, 99, 100, 1] for i in range(40)]
    assert agent_replay._confirmed(bars, [(29, "SELL")])["rejected"]["direction"] == 1
    bars[29][4] = 99
    assert agent_replay._confirmed(bars, [(29, "SELL")])["rejected"]["breakout"] == 1
    bars[29][3:5] = [97, 98]
    event, = agent_replay._confirmed(bars, [(29, "SELL")])["signals"]
    assert event["side"] == "SELL"
    assert event["confirmation"]["m15_end"] == event["at"] == 30*60000
    assert event["confirmation"]["prior_edge"] == 99


def test_charges_and_reserve_do_not_look_at_future_spreads():
    cash = agent_charges.india("NSE", 100000, 100000)
    assert cash == dict(brokerage=60, exchange=6, gst=12, stamp=3, stt=25, sebi=0)
    assert agent_charges.india("BSE", 10000000, 10000000)["brokerage"] == 4000
    events = [dict(at=0, opening=110000, closing=110010, side=s) for s in ("BUY","SELL")]
    agent_charges.attach("FX", events, {0:(3, 5), 240000:(2, 7)}, 1000, 5)
    assert events[0]["charges"] == dict(commission=8, spread=3)
    assert events[1]["charges"] == dict(commission=8, spread=7)
    assert events[0]["reserve"] == events[1]["reserve"] == 11
    assert events[1]["spread_source"] == "MT5"
    assert agent_charges.costs("FX","BUY",110000,110010,1000)["spread"] == 10


def test_two_cost_inclusive_losses_pause_only_after_exit():
    events = [dict(at=i*1200000, side="BUY", opening=110000, closing=p,
                   reserve=10, charges={"fee":10}) for i,p in enumerate([110004,110020,110002,110008,110050])]
    result = dict(signals=events.copy(), rejected={})
    agent_replay._pause(result, 1000, 100000, 1000000, None)
    assert result["paused_at"] == events[3]["at"]+300000
    assert result["rejected"]["paused"] == 1
    assert result["signals"] == events[:4]
    result = dict(signals=events.copy(), rejected={})
    agent_replay._pause(result, 1000, 100000, 1000000, 0)
    assert result["signals"] == events and "paused_at" not in result


def test_cost_screen_checks_only_completed_bars():
    bars = [[i*60000, 10000, 10200, 9800, 10000, 1] for i in range(40)]
    bars[29] = [29*60000, 10000, 10450, 9800, 10400, 1]
    s = dict(venue="NSE",scale=100,bars=bars)
    allowed = agent_replay._selective(s, [(29, "BUY")], {}, 1, 100)
    assert allowed["signals"][0]["typical"] == 400
    assert agent_replay._selective(s, [(29,"BUY")], {}, 1, 201)["rejected"]["cost"] == 1
    s["bars"] = bars[:30]
    assert agent_replay._selective(s, [(29,"BUY")], {}, 1, 100)["signals"][0]["typical"] == 400


def test_revised_cash_uses_two_closed_quarters_and_correct_exit_and_pause():
    bars = [[i*60000, 10000, 10010, 9990, 10000, 1] for i in range(80)]
    bars[0][3] = 9700
    bars[29] = [29*60000, 10000, 10210, 9990, 10200, 1]
    bars[34][4] = 10001
    bars[44][4] = 10002
    s = dict(venue="NSE",scale=100,bars=bars)
    candidates = [(29,"BUY")]
    assert agent_replay._selective(s,candidates,{},1,100)["rejected"]["cost"] == 1
    revised = agent_replay._selective(s,candidates,{},1,100,refined=True)
    assert revised["horizon"] == 15 and revised["signals"][0]["closing"] == 10002
    s["bars"] = bars[:30]
    prefix = agent_replay._selective(s,candidates,{},1,100,refined=True)["signals"][0]
    assert prefix["skip"] == "Gap or session end"
    assert prefix["typical"] == revised["signals"][0]["typical"]
    scheduled = agent_replay._schedule(bars, [(29,"BUY"),(49,"BUY"),(59,"BUY")], 15, 15)
    assert scheduled["cooling"] == 1 and len(scheduled["signals"]) == 2
    scheduled["horizon"] = 15
    scheduled["rejected"] = {}
    agent_replay._pause(scheduled,1,100,100000,100)
    assert scheduled["paused_at"] == 75*60000


def test_revised_forex_rejects_chasing_and_small_bodies():
    bars = [[i*60000, 10000, 10020, 9980, 10000, 1] for i in range(40)]
    bars[29] = [29*60000, 10000, 10060, 9990, 10050, 1]
    bars[30] = [30*60000,10020,10060,10010,10055,1]
    s = dict(venue="FX",scale=100000,bars=bars)
    def run():
        return agent_replay._selective(s, [(30,"BUY")], {}, 1000, 10, refined=True)
    assert run()["horizon"] == 5 and run()["signals"][0]["closing"] == bars[35][4]
    bars[30][2] = bars[30][4] = 10090
    assert run()["rejected"]["extended"] == 1
    bars[30][4] = 10060
    bars[25][1] = bars[25][2] = 10045
    assert run()["rejected"]["body"] == 1


def client():
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app, client=("127.0.0.1", 1000), base_url="http://127.0.0.1:8000")


def test_empty_private_and_read_only():
    api = client()
    response = api.get(ROOT)
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["events"] == [] and result["order_authority"] is False
    assert result["health"]["rank"] == "OFF"
    assert api.get(ROOT+"?stream=bogus").status_code == 422
    assert api.get(ROOT+"?stream=rank&before="+"a"*64).status_code == 409
    assert api.post(ROOT).status_code == 405
    assert api.get(ROOT, headers={"host":"example.org"}).status_code == 403


def test_smt_uses_verified_receipt_time_and_excludes_simulations(monkeypatch):
    sample = dict(event_key="a"*64, status="SMT_CONFIRMED", direction="bullish",
                  transitions=[dict(time=1000, status="SMT_CONFIRMED")],
                  alert_recorded_at=1200, provenance=dict(authority="VERIFIED_MT5_CAPTURE",
                  timeframe="H1", primary=dict(symbol="EURUSD"), comparison=dict(symbol="GBPUSD")))
    simulated = dict(sample, provenance=dict(sample["provenance"], authority="HISTORICAL_SIMULATION"))
    monkeypatch.setattr(routes.agents.indicator_routes, "active_alerts", lambda limit: [sample, simulated])
    event, = client().get(ROOT).json()["events"]
    assert (event["agent"], event["at"], event["peer"]) == ("smt", 1200000, "GBPUSD")


def test_history_chart_and_shadow_join(monkeypatch):
    s = prepare(monkeypatch, ("EURUSD", "AUDUSD"))
    refresh(s)
    assert candidate_trials.advance(paper_desk.FX) == 2
    assert agent_rank.advance()
    s.tick()
    refresh(s)
    s.tick({"AUDUSD":110346, "EURUSD":110346})
    refresh(s)
    s.now += 331000
    assert shadow_review.advance() and shadow_review.advance()
    api = client()
    before = db.rows("SELECT id FROM desk_report ORDER BY id")
    body = api.get(ROOT).json()
    assert "account" not in str(body) and "stream_id" not in str(body)
    rows = body["events"]
    assert len(set(r["id"] for r in rows)) == len(rows)
    assert {r["agent"] for r in rows} == {"paper", "trial", "rank", "shadow"}
    for event in rows:
        if event["agent"] == "rank":
            chart = api.get(ROOT+"/chart/"+event["trial"]).json()
            assert chart["symbol"] == event["symbol"] and chart["at"] == event["at"]
            assert chart["bars"] and chart["bars"][-1]["time"]+60000 <= chart["at"]
            assert event["score"] is None and event["reason"] == "INSUFFICIENT_EVIDENCE"
    assert db.rows("SELECT id FROM desk_report ORDER BY id") == before
    monkeypatch.setattr(routes.agents, "PAGE", 1)
    first = api.get(ROOT+"?stream=trial").json()
    second = api.get(ROOT+"?stream=trial&before="+first["next"]["trial"]).json()
    assert first["events"][0]["symbol"] != second["events"][0]["symbol"]
    assert not second["next"]


def test_open_review_counts_only_admitted_sessions(monkeypatch):
    from types import SimpleNamespace
    from test_walk_review import setup
    from research_backend.app import walk_review

    session, _, _, trial = setup(monkeypatch)
    session.now += 86400000*10
    assert walk_review.advance()
    api = client()
    api.app.state.paper_worker = SimpleNamespace(health="MONITORING")
    body = api.get(ROOT).json()
    review, = body["reviews"]
    assert review["symbol"] == trial["sample"]["symbol"]
    assert review["count"] == 0 and review["target"] == walk_review.SESSIONS
    assert review["updated"] is None
    assert body["lanes"][0]["symbol"] == review["symbol"]
    assert "account" not in str(body) and "stream_id" not in str(body)
