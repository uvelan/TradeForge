"""Actual receipt shapes, produced by the disposable synthetic shadow-review harness."""
from copy import deepcopy

import pytest

from test_paper_runtime import isolated, prepare, refresh
from scripts.paper_example import Example
from research_backend.app import candidate_trials as trials, db, paper_desk, shadow_review as review
from research_backend.app import study_evidence as store, walk_forward, walk_points as points
from research_backend.app.markets.contracts import digest


def evidence(monkeypatch, names=("AUDUSD",), *, resolved=True):
    sim = prepare(monkeypatch,names)
    lanes = refresh(sim)
    assert any(lane["status"] == "RESERVED" for lane in lanes)
    account = paper_desk.FX if "AUDUSD" in names else paper_desk.CASH
    assert trials.advance(account) == len(names)
    if resolved:
        sim.tick()
        refresh(sim)
        sim.tick({name:110346 if name=="AUDUSD" else 10800 for name in names})
        refresh(sim)
    sim.now += 330001
    for _ in names:
        assert review.advance()
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = []
        for key,raw in store.scan(conn,review.KIND):
            outcome = store.read(key,review.KIND,raw)
            trial = store.one(conn,trials.KIND,outcome["source"])
            rows.append((key,outcome,trial))
    return rows


def test_reserved_baseline_and_move_share_one_costed_shadow_receipt(monkeypatch):
    (key,outcome,trial), = evidence(monkeypatch)
    before = deepcopy((outcome,trial))
    with monkeypatch.context() as offline:
        for name in ("rows","one","transaction"):
            offline.setattr(db,name,lambda *a,**k:pytest.fail("Projection tried to reopen a store"))
        selected = points.challenger(trial)
        assert selected["version"] == "FX_GAP_V1_MOVE"
        assert selected["terms"] == dict(peer=None,max_spread=None,min_move=20)
        assert set(selected) == {"id","version","definition","terms"}
        point = points.project(key,outcome,trial,selected["id"],True)
        assert point["baseline_bps"] == point["net_bps"] == 291*10000//109
        assert point["cost_bps"] == 918 and point["traded"] and point["shadow"]
        assert point["known_ms"] == point["decision_ms"] == outcome["decision_ms"]
        assert point["parent"] == trial["parent"] and point["ledger_ok"]
        assert walk_forward.validate([point],as_of_ms=outcome["recorded_ms"]+1)["verdict"] == "UNKNOWN"
        bad = points.project(key,outcome,trial,selected["id"],False)
        assert walk_forward.validate([bad],as_of_ms=outcome["recorded_ms"]+1)["reason"] == "LEDGER_ERROR"
    assert before == (outcome,trial)
    selected["terms"].clear()
    assert points.challenger(trial)["terms"]["min_move"] == 20


def test_small_gap_can_be_a_valid_baseline_trade_and_a_move_abstention(monkeypatch):
    original = Example.append
    def narrow(self, history, **extra):
        if len(history) == 8:
            # The first and third wicks still separate, but the move is only 15 ticks.
            history[6][1]["AUDUSD"] = 110015
            history[7][1]["AUDUSD"] = 110014  # post-close retest
        return original(self,history,**extra)
    monkeypatch.setattr(Example,"append",narrow)
    (key,outcome,trial), = evidence(monkeypatch)
    challenger = points.challenger(trial)
    point = points.project(key,outcome,trial,challenger["id"],True)
    assert point["traded"] is False and point["net_bps"] == 0
    assert point["baseline_bps"] > 0 and point["cost_bps"] > 0


def test_one_review_can_verify_against_its_once_computed_code_pins(monkeypatch):
    (key,outcome,trial), = evidence(monkeypatch)
    current = trials.implementation()
    shadow = review._version()
    selected = points.challenger(trial)
    args = (key,outcome,trial,selected["id"],True)
    expected = points.project(*args)
    def unexpected():
        pytest.fail("Repeated source hashing")
    monkeypatch.setattr(trials,"implementation",unexpected)
    monkeypatch.setattr(review,"_version",unexpected)
    assert points.challenger(trial,trial_code=current) == selected
    assert points.project(*args,trial_code=current,shadow_code=shadow) == expected
    for code,resolver in (("0"*64,shadow),(current,"0"*64),(False,shadow),(current,"")):
        with pytest.raises(ValueError):
            points.project(*args,trial_code=code,shadow_code=resolver)


def test_unpriced_baseline_is_unknown_not_a_zero_return(monkeypatch):
    (key,outcome,trial), = evidence(monkeypatch,resolved=False)
    assert outcome["status"] == "UNKNOWN"
    point = points.project(key,outcome,trial,points.challenger(trial)["id"],True)
    assert point["net_bps"] is point["baseline_bps"] is None
    assert not point["traded"] and point["cost_bps"] == 0
    assert walk_forward.validate([point],as_of_ms=outcome["recorded_ms"]+1)["reason"] == "UNRESOLVED_PAIRS"


def test_first_no_signal_can_register_but_cannot_supply_an_outcome(monkeypatch):
    original = Example.append
    def flat(self, history, **extra):
        for _, prices in history:
            prices.update(AUDUSD=110000)
        return original(self,history,**extra)
    monkeypatch.setattr(Example,"append",flat)
    sim = prepare(monkeypatch)
    assert refresh(sim)[0]["status"] == "NO_SIGNAL"
    assert trials.advance(paper_desk.FX) == 1
    sim.now += 330001
    assert review.advance()
    with db.transaction() as conn:
        conn.execute("BEGIN")
        (key,raw), = store.scan(conn,review.KIND)
        row = store.read(key,review.KIND,raw)
        trial = store.one(conn,trials.KIND,row["source"])
    assert row["status"] == "NO_SETUP"
    selected = points.challenger(trial)
    assert selected["version"] == "FX_GAP_V1_MOVE"
    with pytest.raises(ValueError):
        points.project(key,row,trial,selected["id"],True)


def test_future_peer_cannot_be_part_of_a_verified_trial_family(monkeypatch):
    rows = evidence(monkeypatch,("AUDUSD","EURUSD"))
    for _,outcome,trial in rows:
        assert points.challenger(trial)["version"] == "FX_GAP_V1_MOVE"
        trial["peer"]["stream"]["published_ms"] = outcome["decision_ms"]+1
        with pytest.raises(ValueError):
            points.challenger(trial)


def test_dual_listed_sibling_cannot_borrow_an_actual_reservation(monkeypatch):
    rows = evidence(monkeypatch,("NSE","BSE"))
    assert len(rows) == 2 and rows[0][1]["parent"] == rows[1][1]["parent"]
    for key,outcome,trial in rows:
        challenger = points.challenger(trial)
        assert challenger["version"] == "CASH_TREND_V1_MOVE"
        assert challenger["terms"]["min_move"] == 15
        if outcome["original"] == "RESERVED":
            point = points.project(key,outcome,trial,challenger["id"],True)
            assert point["traded"] and point["net_bps"] == point["baseline_bps"] > 0
        else:
            assert outcome["blocked"] == "ISSUER_LOCK" and trial["sample"]["parent_reserved"]
            with pytest.raises(ValueError):
                points.project(key,outcome,trial,challenger["id"],True)


def test_mutated_trial_and_outcome_fields_cannot_be_rehashed_into_new_evidence(monkeypatch):
    (key,outcome,trial), = evidence(monkeypatch)
    candidate = points.challenger(trial)["id"]
    for bad in (
        dict(mode="SYNTHETIC"), dict(order_authority=True), dict(source="a"*64), dict(parent="b"*64),
        dict(side="SELL"), dict(venue="BSE"), dict(version="OTHER"), dict(code="f"*64),
        dict(reservation="1"*64),dict(evaluation="1"*64),dict(account="wrong"),
        dict(session="FX:2026-02-04"),dict(blocked="LOCK"),dict(original="BLOCKED"),
        dict(decision_ms=outcome["decision_ms"]+1),dict(recorded_ms=outcome["deadline_ms"]),
        dict(plan=dict(outcome["plan"],cost=0)),dict(outcome=dict(outcome["outcome"],exit=1)),
        dict(comparisons=outcome["comparisons"][::-1]),
    ):
        changed = dict(outcome,**bad)
        with pytest.raises(ValueError,match="Incompatible validation outcome"):
            points.project(digest([review.KIND,changed]),changed,trial,candidate,True)
    for field in ("code","rule","source_time","cursor","side","plan"):
        changed = deepcopy(trial)
        sample = changed["sample"]
        if field == "code":
            changed["implementation"] = "f"*64
        elif field == "rule":
            changed["result"]["trials"][2]["terms"]["min_move"] = 1
        elif field in ("source_time","cursor"):
            sample["stream"]["published_ms" if field=="source_time" else "cursor"] = outcome["decision_ms"]+1
        elif field == "side":
            changed["result"]["trials"][0]["side"] = "SELL"
        else:
            sample["shadow"]["plans"]["BUY"]["target"] += 1
        with pytest.raises(ValueError,match="Incompatible validation trial"):
            points.challenger(changed)
    for k,t,ledger in (("0"*64,candidate,True),(key,"f"*64,True),(key,candidate,1)):
        with pytest.raises(ValueError):
            points.project(k,outcome,trial,t,ledger)
