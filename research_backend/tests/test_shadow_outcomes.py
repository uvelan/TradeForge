"""Synthetic, append-order shadow paths. No store, provider, clock or orders."""
from copy import deepcopy
from random import Random

import pytest

from research_backend.app.shadow_outcomes import resolve


KEY, SOURCE = "a"*64, "b"*64
PLAN = dict(identity=KEY, source_id=SOURCE, venue="FX", side="BUY", quantity=1000,
            decision_ms=100, latency_ms=20, expires_ms=200, close_ms=500, deadline_ms=600,
            stop=90, target=120, cost=3)
SHORT = dict(PLAN, side="SELL", stop=110, target=80)
CASH = dict(PLAN, venue="NSE", quantity=10, queue_ahead=2)


def quote(seq, at, bid=100, ask=None, **extras):
    row = dict(identity=KEY, source_id=SOURCE, kind="QUOTE", seq=seq, observed_ms=at,
               received_ms=at, published_ms=at, bid=bid, ask=bid+2 if ask is None and bid is not None else ask)
    return dict(row, **extras)


def silence(seq, start, end):
    return quote(seq, start, kind="GAP", bid=None, ask=None, reason="NO_TICKS",
                 received_ms=end, published_ms=end, start_ms=start, end_ms=end)


def check(plan, rows, status, reason, at=600):
    out = resolve(plan, rows, at_ms=at)
    assert (out["status"], out["reason"]) == (status, reason)
    assert out["order_authority"] is False
    if status in ("PENDING","UNKNOWN","FILL_FAILURE"):
        assert out["net"] is out["exit"] is out["exit_ms"] is out["exit_seq"] is None
    return out


def test_visibility_prefix_and_executable_next_quote_without_future_leakage():
    rows = [quote(1,119,80), quote(3,120,received_ms=121,published_ms=125),
            quote(4,135,98), quote(6,150,125,received_ms=155,published_ms=161)]
    saved = deepcopy(rows)
    check(PLAN,rows,"UNKNOWN","DECISION_NOT_KNOWN",99)
    check(PLAN,rows,"PENDING","WAIT_LATENCY",119)
    assert check(PLAN,rows,"PENDING","WAIT_QUOTE",124)["entry"] is None
    first = check(PLAN,rows,"PENDING","WAIT_EXIT",125)
    assert (first["entry"], first["entry_ms"], first["entry_seq"]) == (102,125,3)
    assert (first["mae"], first["mfe"]) == (2,0)
    before = check(PLAN,rows,"PENDING","WAIT_EXIT",160)
    assert (before["mae"], before["mfe"]) == (4,0)
    altered = rows[:-1]+[dict(rows[-1],bid=-1,source_id="hidden")]
    assert resolve(PLAN,altered,at_ms=160) == before
    closed = check(PLAN,rows,"MISSED_WINNER","TARGET",161)
    assert (closed["exit"], closed["exit_ms"], closed["exit_seq"]) == (125,161,6)
    assert (closed["mae"], closed["mfe"], closed["net"]) == (4,23,20)
    assert resolve(PLAN,rows+[quote(7,180,75)],at_ms=600) == closed
    assert rows == saved


@pytest.mark.parametrize("plan,second,status,reason,entry,exit_price,net", [
    (PLAN,quote(2,160,82),"AVOIDED_LOSS","STOP",102,82,-23),
    (SHORT,quote(2,160,75),"MISSED_WINNER","TARGET",100,77,20),
    (SHORT,quote(2,160,112),"AVOIDED_LOSS","STOP",100,114,-17),
    (PLAN,quote(2,500,105),"BREAKEVEN","TIME",102,105,0),
    (SHORT,quote(2,600,95),"BREAKEVEN","TIME",100,97,0),
    (dict(PLAN,cost=20),quote(2,160,120),"AVOIDED_LOSS","TARGET",102,120,-2)])
def test_exit_uses_observed_opposing_price_and_charges_round_trip_once(
        plan,second,status,reason,entry,exit_price,net):
    answer = check(plan,[quote(1,120),second],status,reason)
    assert (answer["entry"],answer["exit"],answer["net"]) == (entry,exit_price,net)


def test_time_exit_is_predeclared_and_deadline_cannot_invent_a_sale():
    rows = [quote(1,120),quote(2,499,105,published_ms=501),quote(3,590,115,published_ms=601)]
    check(PLAN,rows,"PENDING","WAIT_EXIT",599)
    check(PLAN,rows,"UNKNOWN","UNRESOLVED_HOLDING",1000)
    no_time = dict(PLAN,close_ms=None)
    answer = check(no_time,[quote(1,120),quote(2,600,118)],"UNKNOWN","UNRESOLVED_HOLDING")
    assert answer["entry"] == 102 and answer["mfe"] == 16


def test_first_eligible_quote_fails_without_cherry_picking_a_later_entry():
    for plan,first,reason in (
        (PLAN,quote(1,120,118),"LEVELS_CROSSED"),
        (PLAN,quote(1,120,90),"LEVELS_CROSSED"),
        (dict(PLAN,max_spread=1),quote(1,120),"SPREAD_LIMIT"),
        (CASH,quote(1,120,sell_qty=11,buy_qty=200),"INSUFFICIENT_DEPTH"),
        (dict(CASH,side="SELL",stop=110,target=80),quote(1,120,buy_qty=0,sell_qty=200),"INSUFFICIENT_DEPTH"),
        (PLAN,quote(1,160,published_ms=200),"ENTRY_EXPIRED"),
    ):
        rows = [first,quote(2,170,published_ms=201,sell_qty=20,buy_qty=20),
                quote(3,180,150,published_ms=202,buy_qty=20)]
        outcome = check(plan,rows,"FILL_FAILURE",reason)
        assert outcome["entry"] is outcome["entry_ms"] is outcome["mae"] is outcome["mfe"] is None


def test_unsettled_cash_depth_latches_without_adding_repeated_sizes():
    rows = [quote(1,120,sell_qty=12),quote(2,140,125,buy_qty=7),
            quote(3,150,125,buy_qty=7),quote(4,160,97,buy_qty=12)]
    assert check(CASH,rows,"PENDING","WAIT_DEPTH",155)["mfe"] == 23
    check(CASH,rows[:3],"UNKNOWN","EXIT_DEPTH")
    result = check(CASH,rows,"AVOIDED_LOSS","TARGET")
    assert (result["exit"],result["net"],result["mae"]) == (97,-8,5)
    check(CASH,[quote(1,120,buy_qty=500)],"UNKNOWN","DEPTH_UNKNOWN")
    check(CASH,[rows[0],quote(2,140,125,sell_qty=500)],"UNKNOWN","DEPTH_UNKNOWN")
    short_cash = dict(SHORT,venue="BSE",quantity=12)
    out = check(short_cash,[quote(1,120,buy_qty=12),quote(2,130,78,sell_qty=12)],"MISSED_WINNER","TARGET")
    assert out["net"] == 17


def test_missing_data_is_not_a_missed_fill_or_an_avoided_loss():
    check(PLAN,[],"PENDING","WAIT_QUOTE",199)
    check(PLAN,[],"UNKNOWN","MISSING_QUOTES",200)
    check(PLAN,[quote(1,200)],"UNKNOWN","MISSING_QUOTES",200)
    poll = [silence(1,115,150),silence(2,150,200)]
    check(PLAN,poll,"FILL_FAILURE","ENTRY_EXPIRED",200)
    check(PLAN,poll[1:],"UNKNOWN","MISSING_QUOTES")
    check(PLAN,[quote(1,120),silence(2,121,135),quote(3,142,125)],"MISSED_WINNER","TARGET")
    check(PLAN,[dict(poll[0],reason="PROVIDER_OFFLINE")],"UNKNOWN","GAP")
    check(CASH,poll,"UNKNOWN","GAP")
    check(PLAN,[dict(poll[0],source_id=None)],"UNKNOWN","GAP")
    check(PLAN,[poll[0],quote(2,145,published_ms=152,received_ms=151)],"UNKNOWN","CONFLICTING_COVERAGE")


@pytest.mark.parametrize("change,reason", [
    (dict(source_id="d"*64),"SOURCE_CHANGED"), (dict(identity="f"*64),"IDENTITY_MISMATCH"),
    (dict(seq=1),"INVALID_SEQUENCE"), (dict(seq=True),"INVALID_SEQUENCE"),
    (dict(kind="REVISION"),"REVISED"), (dict(late=True),"LATE"), (dict(kind="GAP"),"GAP"),
    (dict(observed_ms=119),"UNCERTAIN_ORDER"), (dict(observed_ms=120),"UNCERTAIN_ORDER"),
    (dict(ordinal=-1),"INVALID_ORDINAL"), (dict(received_ms=160),"INVALID_CLOCK"),
    (dict(received_ms=129),"INVALID_CLOCK"), (dict(bid=True),"INVALID_BOOK"),
    (dict(ask=85),"INVALID_BOOK"), (dict(kind="OTHER"),"INVALID_QUOTE")])
def test_invalid_intermediate_evidence_prevents_a_later_cherry_picked_label(change,reason):
    middle = dict(quote(2,130,99), **change)
    out = check(PLAN,[quote(1,120),middle,quote(3,190,150)],"UNKNOWN",reason)
    assert out["entry"] == 102


def test_order_clock_source_tick_and_staleness_guards():
    first = quote(1,120,ordinal=2)
    check(PLAN,[first,quote(2,120,121,ordinal=3)],"MISSED_WINNER","TARGET")
    check(PLAN,[first,quote(2,120,121,ordinal=2)],"UNKNOWN","UNCERTAIN_ORDER")
    check(dict(PLAN,after_seq=1),[first],"UNKNOWN","INVALID_SEQUENCE")
    second = quote(2,130,125,received_ms=145,published_ms=145)
    check(PLAN,[dict(first,published_ms=140),second],"UNKNOWN","ENTRY_ORDER_UNKNOWN")
    check(dict(PLAN,max_age_ms=10),[first,second],"UNKNOWN","STALE")
    check(dict(PLAN,tick_size=2),[first,second],"UNKNOWN","OFF_TICK")
    check(PLAN,[dict(first,published_ms=155),second],"UNKNOWN","INVALID_CLOCK")
    raw = [dict(first),dict(second)]
    for row in raw:
        row.pop("published_ms")
        row.pop("source_id")
    unbound = dict(PLAN,source_id=None)
    check(unbound,raw,"MISSED_WINNER","TARGET")
    check(PLAN,raw,"UNKNOWN","SOURCE_CHANGED")


def test_validate_the_whole_publication_before_accepting_a_terminal_price():
    for first,second in ((125,85),(85,125)):
        rows = [quote(1,120),quote(2,150,first),quote(3,150,second)]
        check(PLAN,rows,"UNKNOWN","UNCERTAIN_ORDER")
        rows[1]["ordinal"], rows[2]["ordinal"] = 0,1
        decided = resolve(PLAN,rows,at_ms=150)
        assert decided["exit"] == first
    for kind,reason in (("REVISION","REVISED"),("GAP","GAP")):
        rows = [quote(1,120),quote(2,140,130,published_ms=150),quote(3,150,kind=kind)]
        check(PLAN,rows,"UNKNOWN",reason)


def test_no_tick_range_may_not_contain_an_entry_or_exit_print():
    rows = [quote(1,120),silence(2,120,150),quote(3,160,125)]
    check(PLAN,rows,"UNKNOWN","CONFLICTING_COVERAGE")
    rows = [quote(1,120),silence(2,140,160),quote(3,150,125,received_ms=165,published_ms=170)]
    check(PLAN,rows,"UNKNOWN","CONFLICTING_COVERAGE")
    rows[-1]["observed_ms"] = 160
    check(PLAN,rows,"MISSED_WINNER","TARGET")


@pytest.mark.parametrize("terms,reason", [
    (dict(venue="OTHER"),"UNSUPPORTED_VENUE"), (dict(side="SHORT"),"UNSUPPORTED_SIDE"),
    (dict(quantity=True),"INVALID_SIZE"), (dict(queue_ahead=1),"UNSUPPORTED_QUEUE"),
    (dict(cost=-1),"INVALID_COST"), (dict(stop=121),"INVALID_LEVELS"),
    (dict(tick_size=0),"INVALID_LEVELS"), (dict(max_spread=-1),"INVALID_SPREAD"),
    (dict(source_id="sensitive"),"INVALID_SOURCE"), (dict(after_seq=-1),"INVALID_CURSOR"),
    (dict(latency_ms=0),"INVALID_WINDOW"), (dict(expires_ms=120),"INVALID_WINDOW"),
    (dict(close_ms=600),"INVALID_WINDOW"), (dict(max_age_ms=10001),"INVALID_CLOCK")])
def test_invalid_plans_remain_unknown_and_never_echo_raw_values(terms,reason):
    out = check(dict(PLAN,**terms),[],"UNKNOWN",reason)
    assert "sensitive" not in str(out)


def test_reflected_bid_ask_paths_preserve_long_and_short_outcomes():
    rng = Random(4435)
    for _ in range(100):
        rows = [quote(1,120)]+[quote(i,120+i*20,rng.randrange(81,126)) for i in range(2,22)]
        inverse = [dict(r,bid=200-r["ask"],ask=200-r["bid"]) for r in rows]
        buy, sell = resolve(PLAN,rows,at_ms=600), resolve(SHORT,inverse,at_ms=600)
        for key in ("status","reason","entry_seq","exit_seq","net","mae","mfe"):
            assert buy[key] == sell[key]
        assert buy["entry"]+sell["entry"] == buy["exit"]+sell["exit"] == 200
