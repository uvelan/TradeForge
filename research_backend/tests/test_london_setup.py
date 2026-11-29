from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from research_backend.app.london_setup import evaluate

RULES={"period":2,"tolerance_bps":0.5,"confirmation_bars":1}


def fixture(direction="bullish", day="2026-01-15", shift=False):
    start=int(datetime.fromisoformat(day+"T10:00:00").replace(tzinfo=ZoneInfo("Europe/London")).timestamp())
    lanes=[]
    for peer in (False,True):
        bars=[]
        # Two independently confirmed pivots at identical M15 opens. The primary makes
        # a lower low, the peer a higher low; reflect the complete tape for bearish SMT.
        for quarter in range(10):
            for minute in range(15):
                q=quarter-(1 if peer and shift else 0)
                extreme=1.095 if q==2 else (1.097 if peer else 1.093) if q==6 else 1.1002
                bars.append(dict(time=start+(quarter-10)*900+minute*60,open=1.101,close=1.101,
                                 low=extreme,high=1.103))
        sequence=[(1.101,1.1011,1.1006,1.1007),(1.1007,1.1008,1.10035,1.1004),
                  (1.1004,1.1014,1.1003,1.1013),(1.1013,1.1015,1.1011,1.1014),
                  (1.1014,1.1015,1.1011,1.10125)]
        bars=bars[:-2]
        for i,(o,h,l,c) in enumerate(sequence):
            bars.append(dict(time=start+(i-2)*60,open=o,high=h,low=l,close=c))
        if direction=="bearish":
            for r in bars:
                r.update(open=round(2.202-r["open"],5),close=round(2.202-r["close"],5),
                         low=round(2.202-r["high"],5),high=round(2.202-r["low"],5))
        lanes.append({"candles":bars,"partitions":[{"id":"peer" if peer else "primary","sha256":"a"*64}]})
    return start,*lanes


def candidate(lanes,at,sweep=False):
    start,market,peer=lanes
    rows=evaluate(market,peer,start+at,RULES,sweep)["candidates"]
    return next((r for r in rows if r["trigger"]==start),None)


@pytest.mark.parametrize("day,hour",[("2026-01-15",10),("2026-07-15",9),("2026-03-29",9),("2026-10-25",10)])
@pytest.mark.parametrize("side,zone",[("bullish",[110080,110110]),("bearish",[110090,110120])])
def test_worked_session_forward_and_backward(day,hour,side,zone):
    lanes=fixture(side,day)
    start=lanes[0]
    assert datetime.fromtimestamp(start,ZoneInfo("UTC")).hour==hour
    assert candidate(lanes,59) is None
    trigger=candidate(lanes,60)
    assert trigger["reference_points"]==110100 and trigger["confirmed_at"]==start+60
    assert trigger["state"]=="PENDING"
    smt=trigger["smt"]
    for lane in ("primary","comparison"):
        assert (smt[lane]["previous"]["time"],smt[lane]["current"]["time"])==(start-7200,start-3600)
    assert (smt["transitions"][0]["time"],smt["confirmed_at"],smt["available_at"])==(start-900,start,start)
    assert "zone_points" not in candidate(lanes,119)
    formed=candidate(lanes,120)
    assert formed["zone_points"]==zone and formed["state"]=="PENDING"
    assert candidate(lanes,179)["state"]=="PENDING"
    decision=candidate(lanes,180)
    assert decision["state"]=="MATCHED" and decision["decision_at"]==start+180
    assert decision["decision_open"]==start+120
    assert candidate(lanes,120)==formed and candidate(lanes,60)==trigger


@pytest.mark.parametrize("control,reason",[
    ("equal","strictly through"),("wick","strictly through"),("zero","positive-width"),
    ("far","far edge"),("peer","paired M15"),("shift","direction-matching"),("missing","boundary unavailable"),
    ("sweep","swing"),("expiry","expired")])
def test_controls(control,reason):
    lanes=fixture(shift=control=="shift")
    start,market,peer=lanes
    bars=market["candles"]
    if control=="equal": bars[-3]["close"]=1.101
    if control=="wick": bars[-3]["close"]=1.10099
    if control=="zero": bars[-2]["low"]=1.10080
    if control=="far": bars[-1].update(low=1.10070,close=1.10075)
    if control=="peer": del peer["candles"][-6]
    if control=="missing": del bars[-4]
    if control=="expiry":
        bars.pop()
        for i in range(2,15):
            bars.append(dict(time=start+i*60,open=1.10125,close=1.10125,high=1.1014,low=1.10110 if i==14 else 1.10120))
    result=candidate(lanes,900 if control=="expiry" else 180,control=="sweep")
    assert result["state"] in ("UNAVAILABLE","FAILED") and reason in result["reason"]


def test_delayed_retest_prefix_never_backdates_a_decision():
    lanes=fixture()
    start,market,_=lanes
    market["candles"][-1].update(low=1.10120,available_at=start+260)
    market["candles"].append(dict(time=start+180,open=1.10125,high=1.1014,low=1.1011,close=1.1013))
    for seconds in (240,259):
        assert candidate(lanes,seconds)["state"]=="UNAVAILABLE"
    decision=candidate(lanes,260)
    assert (decision["decision_open"],decision["decision_at"])==(start+180,start+260)


def test_delayed_m15_witness_is_visible_in_smt_receipt():
    lanes=fixture()
    start,_,peer=lanes
    for bar in peer["candles"]:
        if bar["time"]==start-60:
            bar["available_at"]=start+59
    evidence=candidate(lanes,60)["smt"]
    assert evidence["confirmed_at"]==start and evidence["available_at"]==start+59


@pytest.mark.parametrize("same_bar",[True,False])
def test_swing_reclaim_must_share_the_sweep_candle(same_bar):
    lanes=fixture()
    start,market,peer=lanes
    bars=market["candles"]
    # Recent unique M1 low, confirmed well before 09:58. Keep the M15 swing unchanged.
    for row in bars[-16:-5]:
        row["low"]=1.10065
    bars[-11]["low"]=1.10050
    if same_bar:
        bars[-5].update(low=1.10045,close=1.10070)
    else:
        bars[-5].update(low=1.10045,close=1.10048)
        bars[-4].update(open=1.10048,high=1.10080,close=1.10040)
        # Trigger starts above the prior swing, so its own wick cannot supply a reclaim.
        bars[-3].update(open=1.10060,low=1.10055)
    observed=candidate(lanes,180,True)
    assert observed["state"]==("MATCHED" if same_bar else "FAILED")
    assert observed["sweep"]["pivot"]==bars[-11]["time"]


def test_failed_trigger_bookmark_keeps_trigger_and_clock_during_later_inspection():
    lanes=fixture()
    lanes[1]["candles"][-3]["close"]=1.101
    result=candidate(lanes,300)
    assert (result["decision_open"],result["decision_at"])==(lanes[0],lanes[0]+60)


def test_doji_breaks_reference_run_and_does_not_supply_a_trigger():
    lanes=fixture()
    start,market,_=lanes
    market["candles"][-4]["close"]=market["candles"][-4]["open"]
    assert candidate(lanes,180) is None
    market["candles"][-3]["close"]=market["candles"][-3]["open"]
    assert candidate(lanes,180) is None


@pytest.mark.parametrize("delivery,eligible", [(0,True), (897,True), (900,False)])
def test_window_uses_the_delivered_trigger_close(delivery,eligible):
    start,market,peer=fixture()
    # The same sequence now has A at 09:57, B at 09:58, C at 09:59.
    for bar,source in zip(market["candles"][-7:-2], [dict(r) for r in market["candles"][-5:]]):
        bar.update({k:v for k,v in source.items() if k!="time"})
    trigger=start-120
    market["candles"][-5]["available_at"]=start+delivery
    if delivery:
        market["candles"][-3]["available_at"]=start+delivery+2
    def find(seconds):
        return next((c for c in evaluate(market,peer,start+seconds,RULES)["candidates"]
                     if c["trigger"]==trigger), None)
    assert find(delivery-1) is None
    result=find(max(60,delivery+2))
    if eligible:
        assert result["state"]=="MATCHED"
        assert result["confirmed_at"]==start+delivery
        assert (result["decision_open"],result["decision_at"])==(start,max(start+60,start+delivery+2))
        # C is also the last M1 witness for the M15 confirmation. If it arrives
        # after B, a later replay must not retroactively qualify the trigger.
        market["candles"][-4]["available_at"]=start+delivery+1
        assert find(max(60,delivery+2))["state"]=="UNAVAILABLE"
    else:
        assert result is None


@pytest.mark.parametrize("side", ["bullish","bearish"])
def test_last_pre_run_close_cannot_hide_an_earlier_confirmed_swing(side):
    lanes=fixture(side)
    start,market,_=lanes
    bars=market["candles"]
    extreme="low" if side=="bullish" else "high"
    def level(price):
        return price if side=="bullish" else round(2.202-price,5)
    for row in bars[-16:-5]:
        row[extreme]=level(1.10065)
    bars[-11][extreme]=level(1.10050)
    bars[-5][extreme]=level(1.10045)
    before=candidate(lanes,180,True)
    assert before["state"]=="MATCHED" and before["sweep"]["confirmed"]<before["reference"]
    # Even on time, this close arrives exactly at the run start, so its
    # evidence cannot establish a swing strictly before the run.
    bars[-6]["available_at"]=start-120+1
    after=candidate(lanes,180,True)
    assert (after["state"],after["sweep"])==("MATCHED",before["sweep"])
