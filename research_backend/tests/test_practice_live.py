"""Local teaching frames only. Never start the API, open a store or read a provider."""
from contextlib import contextmanager
from copy import deepcopy

import pytest

from research_backend.app import practice_live as live

M = 60_000
END = 1_770_181_200_000
NOW = END + 2_500
FX, CASH, PIN = "a"*64, "b"*64, "c"*64


def candle(index, price, width=10):
    start = END+index*M
    def prices(base):
        return dict(open=base, low=base-width, high=base+width, close=base)
    return dict(start_ms=start, end_ms=start+M, count=8, closed=True, gap=False,
                bid=prices(price), ask=prices(price+5))


def lane(cash=False):
    prices = [10000]+[10600]*5+[10700] if cash else [109990,110020,110070]
    return dict(identity=CASH if cash else FX, symbol="M&M" if cash else "EURUSD",
                venue="NSE" if cash else "FX", source="KITE" if cash else "MT5",
                scale=100 if cash else 100000, receipt=PIN, decision_ms=NOW-100,
                status="NO_SIGNAL", reason=None,
                fresh=True, age_ms=200, observed_ms=NOW-200, bid=prices[-1], ask=prices[-1]+5,
                bars=[candle(i-len(prices), p) for i,p in enumerate(prices)],
                entry=None, stop=None, target=None, planned_rr_bps=None, effective_rr_bps=None)


def frame(*lanes):
    return dict(mode="PAPER", state="RUNNING", view="SNAPSHOT",
                at_ms=NOW, order_authority=False, lanes=list(lanes))


def states(report):
    return [item["state"] for item in report["conditions"]]


def test_complete_gap_replay_is_frozen_to_the_frame_and_uses_only_bid_wicks():
    fx = lane()
    fx["bars"].append(dict(candle(0, 91000), closed=False, count=1))
    page = dict(frame(fx), state="REPLAY", view="REPLAY")
    fx["decision_ms"] = NOW
    before = deepcopy(page)
    out = live.project(page, FX, live.GAP)
    assert page == before
    assert (out["mode"], out["view"], out["at_ms"]) == ("PAPER", "REPLAY", NOW)
    assert not out["order_authority"] and "Recorded" in out["quality"]
    assert (out["decision_ms"], out["observed_ms"]) == (NOW, NOW-200)
    assert (out["zone"], out["decimals"]) == ({"low":1.1, "high":1.1006}, 5)
    assert states(out) == ["PASSED"]*3
    assert [b["at_ms"] for b in out["bars"]] == [END-2*M, END-M, END]
    assert out["bars"][-1] == dict(
        at_ms=END, open=1.1007, high=1.1008, low=1.1006, close=1.1007)
    fx["bars"][-1]["bid"].clear()
    assert live.project(page, FX, live.GAP) == out


@pytest.mark.parametrize("price,condition", [(110010,"FAILED"), (109995,"FAILED"), (109900,"PASSED")])
def test_strict_geometry_does_not_create_a_gap_at_a_touch(price,condition):
    fx = lane()
    fx["bars"][-1] = candle(-1, price)
    result = live.project(frame(fx), FX, live.GAP)
    assert states(result)[-1] == condition
    if condition == "PASSED":
        assert "Bearish" in result["conditions"][-1]["detail"]
        assert result["zone"] == {"low":1.0991, "high":1.0998}
    else:
        assert "zone" not in result


def test_cash_close_only_baseline_and_missing_volume_are_distinct():
    cash = lane(True)
    page = frame(cash)
    result = live.project(page, CASH, live.TREND)
    assert (result["symbol"], result["decimals"]) == ("M&M",2)
    assert states(result) == ["PASSED"]*4+["UNAVAILABLE"]
    assert [level["price"] for level in result["levels"]] == [106,105]
    cash["bars"][-1] = candle(-1, 10500)
    assert states(live.project(page,CASH,live.TREND))[-2] == "FAILED"
    cash["bars"][0] = candle(-7, 10600)
    assert states(live.project(page,CASH,live.TREND))[-3] == "FAILED"
    for row in cash["bars"]:
        row["count"] = 1234567
    missing = live.project(page,CASH,live.VWAP)
    assert states(missing) == ["PASSED","UNAVAILABLE"] and not missing["levels"]
    assert "traded volume" in missing["conditions"][-1]["detail"]
    for method in (live.GAP, live.SPLIT):
        assert states(live.project(page,CASH,method))[-1] == "UNAVAILABLE"


def test_decision_receipt_is_distinct_from_full_candidate_and_policy_evidence():
    fx = lane()
    page = frame(fx)
    assert states(live.project(page,FX,live.RR))[-1] == "PENDING"
    wait = live.project(page,FX,live.WAIT)
    assert states(wait) == ["PASSED","PASSED","UNAVAILABLE"]
    fx.update(status="OPEN", entry=110040, stop=109940, target=110260,
              planned_rr_bps=22000, effective_rr_bps=19090)
    rr = live.project(page,FX,live.RR)
    assert [r["price"] for r in rr["levels"]] == [1.1004,1.0994,1.1026]
    assert states(rr) == ["PASSED","PASSED","UNAVAILABLE"]
    assert "1.9090" in rr["conditions"][1]["detail"]
    assert states(live.project(page,FX,live.WAIT))[-2] == "FAILED"
    fx["stop"] = 110050
    with pytest.raises(ValueError):
        live.project(page,FX,live.RR)


def test_stale_paused_and_unverified_feeds_never_label_a_live_setup():
    fx = lane()
    for state in ("PAUSED","EMERGENCY","OFF"):
        result = live.project(dict(frame(fx),state=state),FX,live.GAP)
        assert states(result) == ["UNAVAILABLE"] and "zone" not in result
    fx.update(fresh=False)
    assert states(live.project(frame(fx),FX,live.GAP)) == ["UNAVAILABLE"]
    fx.update(observed_ms=NOW-10001, age_ms=10001)
    # No recently closed minute can have been observed at that time.
    fx["bars"].pop()
    report = live.project(frame(fx),FX,live.GAP)
    assert states(report) == ["EXPIRED"] and "Stale" in report["quality"]
    fx.update(observed_ms=None, age_ms=None, bars=[], bid=None, ask=None)
    empty = live.project(frame(fx),FX,live.GAP)
    assert not empty["bars"] and states(empty) == ["UNAVAILABLE"]


def test_a_hole_or_forming_third_bar_cannot_use_earlier_candles():
    for index in (0,1,2):
        fx = lane()
        fx["bars"].insert(0,candle(-4, 95000))
        fx["bars"][index+1].update(gap=True, closed=False)
        report = live.project(frame(fx), FX, live.GAP)
        assert states(report)[-1] == "PENDING" and "zone" not in report
    fx = lane()
    fx["bars"].pop(1)
    assert len(live.project(frame(fx), FX, live.GAP)["bars"]) == 1


@pytest.mark.parametrize("problem", ["authority","synthetic","duplicate","missing","scale","future",
                                     "clock","off_grid","inverted","early","cross","source","order"])
def test_invalid_or_unavailable_identity_fails_closed(problem):
    fx = lane()
    page = frame(fx)
    if problem == "authority":
        page["order_authority"] = True
    elif problem == "synthetic":
        page["mode"] = "SYNTHETIC"
    elif problem == "duplicate":
        page["lanes"].append(fx)
    elif problem == "missing":
        page["lanes"].clear()
    elif problem == "scale":
        fx["scale"] = 100
    elif problem == "future":
        fx["decision_ms"] = NOW+1
    elif problem == "clock":
        fx["observed_ms"] = NOW+1
    elif problem == "off_grid":
        fx["bars"][0]["start_ms"] += 1
    elif problem == "inverted":
        fx["bars"][0]["bid"]["high"] = 5
    elif problem == "early":
        page["at_ms"] = END+1999
        fx.update(decision_ms=END, observed_ms=END+1799)
    elif problem == "cross":
        fx["ask"] = 1
    elif problem == "source":
        fx["source"] = "SYNTHETIC"
    else:
        fx["bars"].reverse()
    with pytest.raises(ValueError, match="Invalid lesson evidence"):
        live.project(page, FX, live.GAP)


@pytest.fixture
def readings(monkeypatch):
    from research_backend.app import db, paper_charts
    from research_backend.app.markets import eligibility, feature_checks, providers, stream_plan
    assert live.MAX_AGE_MS == eligibility.MAX_AGE_MS
    log = []
    cash = lane(True)
    plan = dict(enabled=True, profile="local", revision="d"*64, groups=[dict(
        stream_id="e"*64, provider="KITE", venue="NSE", members=[dict(
            symbol="M&M", identity=CASH, scale=100, mapping_version="f"*64)])])
    page = frame(lane())
    class FakeReader:
        def execute(self, sql):
            assert sql == "BEGIN"
            log.append(sql)
    @contextmanager
    def transaction():
        yield FakeReader()
    def read(conn):
        assert type(conn) is FakeReader
        log.append("read")
        return plan
    def point(conn, plan, group, member, at, minutes, window):
        assert type(conn) is FakeReader and member["identity"] == CASH
        assert at == NOW and minutes == 8
        log.append("point")
        values = dict(cash, seq=8, quote_seq=8, cursor=at, received_ms=at-120, published_ms=at-100,
                      active=True, status="OPEN", source_id=PIN, expected_source_id=PIN,
                      gaps=[], session_start_ms=END-10*M)
        values["bars"] = [dict(b,source_id=PIN) for b in cash["bars"]]
        return values, {}
    monkeypatch.setattr(db,"transaction",transaction)
    monkeypatch.setattr(paper_charts,"charts",lambda receipt:page)
    monkeypatch.setattr(stream_plan,"read",read)
    monkeypatch.setattr(stream_plan,"_profile",lambda:"local")
    monkeypatch.setattr(stream_plan,"window",lambda *_:("OPEN", [], None))
    monkeypatch.setattr(feature_checks,"_point",point)
    monkeypatch.setattr(providers,"now",lambda:NOW)
    for name in ("read","env","client"):
        monkeypatch.setattr(providers,name,lambda *_:pytest.fail("No external access"))
    return page, plan, log, cash


def test_follow_approved_observation_without_paper_and_never_record_a_check(readings):
    page, plan, log, cash = readings
    page.update(state="OFF",lanes=[])
    result = live.observe(live.TREND)
    assert result["mode"] == result["projection"]["mode"] == "OBSERVATION"
    assert not result["order_authority"] and result["receipt"] is None
    assert result["selected"] == CASH and states(result["projection"]) == ["PASSED"]*4+["UNAVAILABLE"]
    assert result["projection"]["observed_ms"] == NOW-200
    assert result["projection"]["bars"][-1]["at_ms"] == END
    assert log == ["BEGIN","read","read","point"]
    assert states(live.observe(live.RR,CASH)["projection"])[-1] == "UNAVAILABLE"
    cash["bars"].pop(0)
    assert states(live.observe(live.TREND,CASH)["projection"]) == ["PENDING"]
    plan.update(enabled=False)
    assert live.observe(live.TREND,CASH)["projection"] is None


def test_paper_and_observation_choices_never_switch_missing_selection(readings):
    page, plan, log, _ = readings
    result = live.observe(live.GAP)
    assert result["mode"] == "PAPER" and result["selected"] == FX and result["receipt"] == PIN
    assert {o["identity"] for o in result["options"]} == {FX,CASH}
    assert "point" not in log
    assert live.observe(live.TREND)["selected"] == CASH
    missing = live.observe(live.GAP,"f"*64)
    assert missing["selected"] is missing["projection"] is None
    plan["profile"] = "different"
    with pytest.raises(ValueError):
        live.observe(live.TREND,CASH)


def test_replay_never_substitutes_another_decision_or_live_observation(readings):
    page, _, log, _ = readings
    page.update(state="REPLAY", view="REPLAY")
    page["lanes"][0]["decision_ms"] = NOW
    page["lanes"].append(dict(lane(True), receipt="b"*64))
    exact = live.observe(live.GAP, FX, PIN)
    assert exact["receipt"] == PIN and exact["projection"]["view"] == "REPLAY"
    assert [o["identity"] for o in exact["options"]] == [FX]
    assert live.observe(live.TREND,CASH,PIN)["projection"] is None
    assert live.observe(live.GAP,FX,"e"*64)["projection"] is None
    assert not log
