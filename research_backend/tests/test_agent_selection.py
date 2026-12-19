"""No model, broker, clock, storage or provider access."""
from copy import deepcopy
from hashlib import sha256
import json
from random import Random

import pytest

from research_backend.app.agent_selection import select


AT = 1_770_181_202_000
CLOSE = AT - 2000


def pin(text):
    return sha256(text.encode()).hexdigest()


def instrument(symbol, venue="FX", **changes):
    item = dict(identity=pin(venue+symbol), symbol=symbol, venue=venue, issuer=symbol.replace("&","_"),
                group="Group:"+symbol.replace("&","_"), quality=8000, locked=False, review_ms=AT)
    return dict(item, **changes)


A = instrument("EURUSD")
B = instrument("GBPUSD")
C = instrument("M&M","NSE",issuer="INE000A01001")
D = instrument("TWO","BSE",issuer="INE000A01002")


def held(item):
    return {k:item[k] for k in ("identity","issuer","group")}


def signal(item=A, version="GAP", score=100, **changes):
    scope = item["identity"]+version
    raw = dict(identity=item["identity"], version=version, definition=pin("definition"+scope),
               parent=pin("parent"+item["identity"]), side="BUY", cutoff_ms=CLOSE, at_ms=AT,
               score_bps=score, reason="QUALIFIED", evidence=pin("evidence"+scope))
    return dict(raw, **changes)


def choose(rows, items=None, *, existing=(), slots=4):
    decision = select(rows, at_ms=AT, universe=items if items is not None else [A],
                      occupied=[held(item) for item in existing], max_slots=slots)
    assert decision["mode"] == "SHADOW" and decision["order_authority"] is False
    assert len(decision["decisions"]) == len(rows)
    assert all(d["disposition"] for d in decision["decisions"])
    assert all(d["disposition"] == "SELECTED" for d in decision["selected"])
    assert len(decision["selected"]) <= max(0,slots-len(existing))
    return decision


def labels(data):
    return {r["version"]:r["disposition"] for r in data["decisions"]}


def test_quality_precedes_score_across_symbols_but_versions_compete_on_the_same_measure():
    items = [A,dict(B,quality=9000),C,D]
    rows = [signal(A,"WEAK",50),signal(A,"STRONG",700),signal(B,"SMALL",1),
            signal(C,"TREND",300),signal(D,"SWING",200)]
    saved = deepcopy((rows,items))
    data = choose(rows,items,slots=3)
    assert [r["version"] for r in data["selected"]] == ["SMALL","STRONG","TREND"]
    assert labels(data)["WEAK"] == "LOWER_SCORE" and labels(data)["SWING"] == "CAPACITY"
    assert data["reason"] == "SELECTED" and data["remaining"] == 0 and data["occupied"] == 0
    assert data["selected"][2]["symbol"] == "M&M"
    data["selected"][0]["score_bps"] = 0
    assert next(r for r in data["decisions"] if r["version"] == "SMALL")["score_bps"] == 1
    assert saved == (rows,items)


def test_preserves_an_occupied_locked_lane_and_reserves_external_holdings():
    outside = instrument("AUDUSD", group=C["group"].lower())
    items = [dict(A,locked=True), B, C, D]
    rows = [signal(item,version=f"R{i}",score=50-i) for i,item in enumerate(items)]
    decision = choose(rows,items,existing=(A,outside),slots=3)
    assert labels(decision) == {"R0":"OCCUPIED","R1":"SELECTED","R2":"GROUP_OCCUPIED","R3":"CAPACITY"}
    assert decision["occupied"] == 2 and decision["remaining"] == 0
    full = choose(rows,items,existing=(A,B,C,D))
    assert full["reason"] == "CAPACITY" and not full["selected"] and full["occupied"] == 4
    assert not choose(rows,items,existing=(A,B),slots=1)["selected"]
    assert not choose(rows,items,slots=0)["selected"]
    other_listing = instrument("MM2","BSE",issuer=C["issuer"].lower())
    assert labels(choose([signal(C)], [C], existing=(other_listing,))) == {"GAP":"ISSUER_OCCUPIED"}


@pytest.mark.parametrize("change,reason", [
    (dict(locked=True),"LOCKED"), (dict(review_ms=AT+1),"REVIEW_NOT_DUE"),
    (dict(quality=0),"INSUFFICIENT_QUALITY")])
def test_lock_interval_and_quality_cannot_be_overridden_by_a_large_score(change,reason):
    result = choose([signal(score=1000000)],[dict(A,**change)])
    assert result["reason"] == "ABSTAIN" and labels(result) == {"GAP":reason}


def test_no_action_dominates_unverified_negative_missing_or_stale_evidence():
    rows = [signal(A,"REJECTED",100000,reason="TOO_MANY_UNKNOWN"),
            signal(A,"UNKNOWN",None), signal(A,"ZERO",0), signal(A,"LOSS",-1),
            signal(A,"OLD",at_ms=AT-1), signal(A,"FUTURE",at_ms=AT+1),
            signal(A,"OLD_BAR",cutoff_ms=AT-60000), signal(A,"NEW_BAR",cutoff_ms=AT+1),
            signal(B,"FOREIGN")]
    result = choose(rows)
    assert not result["selected"] and result["reason"] == "ABSTAIN"
    assert labels(result) == {"REJECTED":"INELIGIBLE","UNKNOWN":"MISSING_SCORE",
                              "ZERO":"NO_ADVANTAGE","LOSS":"NO_ADVANTAGE","OLD":"STALE_SCORE",
                              "FUTURE":"FUTURE_SCORE","OLD_BAR":"STALE_CUTOFF",
                              "NEW_BAR":"FUTURE_CUTOFF","FOREIGN":"UNKNOWN_INSTRUMENT"}
    assert next(r for r in result["decisions"] if r["version"] == "FOREIGN")["symbol"] is None
    assert choose([],[])["reason"] == "NO_CANDIDATES"
    assert choose([signal(cutoff_ms=AT-59999)])["reason"] == "SELECTED"


def test_definition_tie_is_independent_of_labels_and_aliases():
    first = signal(version="ZZZ",definition="0"*64)
    last = signal(version="AAA",definition="f"*64)
    ordinary = choose([last,first])
    assert ordinary["selected"][0]["version"] == "ZZZ"
    assert labels(ordinary)["AAA"] == "DEFINITION_TIEBREAK"
    copies = choose([first,dict(first,version="COPY"),last,first])
    assert len(copies["selected"]) == 1 and copies["selected"][0]["definition"] == first["definition"]
    assert [r["disposition"] for r in copies["decisions"]].count("DUPLICATE_DEFINITION") == 2


@pytest.mark.parametrize("changed, disposition", [
    (dict(definition="f"*64),"DUPLICATE_CONFLICT"),
    (dict(evidence="e"*64),"DUPLICATE_CONFLICT"),
    (dict(score_bps=0),"DUPLICATE_CONFLICT"),
    (dict(reason="INSUFFICIENT_EVIDENCE"),"DUPLICATE_CONFLICT"),
    (dict(version="COPY",score_bps=99),"DUPLICATE_CONFLICT"),
    (dict(version="DIFFERENT",definition="e"*64,cutoff_ms=CLOSE+1),"CUTOFF_MISMATCH"),
    (dict(version="DIFFERENT",definition="e"*64,parent="d"*64),"PARENT_MISMATCH"),
    (dict(version="DIFFERENT",definition="e"*64,side="SELL"),"DIRECTION_CONFLICT")])
def test_corrupt_duplicate_and_conflicting_direction_abstain_on_that_instrument(changed,disposition):
    primary = signal()
    data = choose([primary, dict(primary,**changed),signal(B,"SAFE")],[A,B])
    assert [r["version"] for r in data["selected"]] == ["SAFE"]
    assert [r["disposition"] for r in data["decisions"]].count(disposition) == 2


def test_one_opportunity_issuer_or_correlated_exposure_can_never_fill_two_slots():
    shared = pin("same market event")
    rows = [signal(A,"FIRST",401,parent=shared), signal(B,"SECOND",400,parent=shared),
            signal(C,"THIRD",100), signal(D,"FOURTH",10)]
    data = choose(rows,[A,B,dict(C,group=A["group"].lower()),dict(D,issuer=A["issuer"])])
    assert labels(data) == {"FIRST":"SELECTED","SECOND":"PARENT_LIMIT",
                            "THIRD":"GROUP_LIMIT","FOURTH":"ISSUER_LIMIT"}
    dual = [C,dict(D, issuer=C["issuer"].lower())]
    contradiction = choose([signal(C),signal(D,side="SELL")],dual)
    assert not contradiction["selected"]
    assert set(labels(contradiction).values()) == {"DIRECTION_CONFLICT"}
    # A shared risk bucket limits concentration. Independent issuers are
    # distinct events, even when their signal directions differ.
    correlated = choose([signal(A,"STRONG",250),signal(B,"OTHER",100,side="SELL")],
                        [dict(A,group="USD"),dict(B,group="USD")])
    assert labels(correlated) == {"STRONG":"SELECTED","OTHER":"GROUP_LIMIT"}


def test_ties_do_not_use_lexical_instrument_order_or_weaker_substitutes():
    items = [A,B,C,D]
    rows = [signal(A,"TOP",201),signal(B,"TIE1",200),signal(C,"TIE2",200),signal(D,"NEXT",99)]
    result = choose(rows,items,slots=2)
    assert result["remaining"] == 1
    assert labels(result) == {"TOP":"SELECTED","TIE1":"CAPACITY_TIE","TIE2":"CAPACITY_TIE","NEXT":"CAPACITY"}
    paired = [A,dict(B,group="FX"),dict(C,group="fx"),dict(D,group="FX")]
    correlated = choose(rows,paired)
    assert labels(correlated) == {"TOP":"SELECTED","TIE1":"EXPOSURE_TIE",
                                  "TIE2":"EXPOSURE_TIE","NEXT":"EXPOSURE_TIE"}


def test_shuffle_workers_and_json_keys_without_changing_the_complete_snapshot():
    rng = Random(177)
    universe = [A,B,C,D]
    rows = [signal(item,f"RULE_{i}",score=rng.randrange(1,40)) for item in universe for i in range(32)]
    original = json.dumps(choose(rows,universe))
    for _ in range(60):
        rng.shuffle(rows)
        rng.shuffle(universe)
        rows = [dict(reversed(list(r.items()))) for r in rows]
        assert json.dumps(choose(rows,universe)) == original


@pytest.mark.parametrize("change", [
    dict(rows=[signal()]*129),dict(universe=[A,B,C,D,instrument("NZDUSD")]),
    dict(max_slots=5),dict(max_slots=-1),dict(max_slots=True),dict(at_ms=1.5),
    dict(rows=[dict(signal(), fabricated="sensitive")]),dict(rows=[signal(score=True)]),
    dict(rows=[signal(side="EXIT")]),dict(rows=[signal(reason="qualified")]),
    dict(rows=[signal(evidence="private")]),dict(rows=[signal(version="contains spaces")]),
    dict(universe=[dict(A,symbol="MISSING")]),dict(universe=[dict(C,symbol="???")]),
    dict(universe=[dict(A,venue="NYSE")]), dict(universe=[dict(A,group="")]),
    dict(universe=[dict(A,issuer="unknown / private")]), dict(universe=[dict(A,quality=10001)]),
    dict(universe=[dict(A,locked=0)]),dict(universe=[dict(A,review_ms=False)]),
    dict(universe=[A,A]), dict(universe=[A,dict(A,identity=B["identity"])]),
    dict(occupied=[held(A),held(A)]), dict(occupied=[dict(held(A),group="OTHER")]),
    dict(occupied=[dict(held(A),quantity=1)])])
def test_malformed_or_untrusted_snapshot_fails_closed(change):
    args = dict(rows=[signal()],at_ms=AT,universe=[A],occupied=[])
    with pytest.raises(ValueError,match="Invalid shadow selection snapshot") as exc:
        select(**(args|change))
    assert "private" not in str(exc.value) and "sensitive" not in str(exc.value)
