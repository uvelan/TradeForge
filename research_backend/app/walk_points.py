"""Adapt one verified paper decision and its shadow outcome for the fixed MOVE review.

The caller supplies original records from study_evidence.read, checks the paper
ledger independently, and reserves the evaluation interval. These functions
perform no store or provider reads. Local code digests must still match. The
review loop can supply its own once-computed code pins for a single snapshot.
"""
import re

from fastapi import HTTPException

from . import agent_points, candidate_trials, paper_budget, paper_goals, paper_orders, paper_session
from . import shadow_plan, shadow_review
from .markets.contracts import digest


def _require(valid):
    if not valid:
        raise ValueError("Incompatible validation evidence")


def _key(value):
    return type(value) is str and re.fullmatch("[a-f0-9]{64}",value)


def _number(value, minimum=0):
    return type(value) is int and minimum <= value < 2**53


def _verified(trial, *, trial_code=None):
    code = candidate_trials.implementation() if trial_code is None else trial_code
    _require(_key(code) and trial["implementation"] == code and trial["mode"] == "RESEARCH"
             and trial["order_authority"] is False and _key(trial["source"]))
    sample = trial["sample"]
    cut, stream = sample["cut"], sample["stream"]
    item, data = cut["item"], cut["assessment"]
    at, identity = data["at_ms"], item["identity"]
    candidate_trials._validate(sample,identity,at)
    peer = trial["peer"]
    if peer is not None:
        _require(peer["market"] == sample["market"] and peer["issuer"] != sample["issuer"]
                 and peer["symbol"] != sample["symbol"])
        candidate_trials._validate(peer,peer["cut"]["item"]["identity"],at)
    fx = item["venue"] == "FX"
    _require(trial["account"] == paper_session.SUPERVISED[0 if fx else 1]
             and sample["market"] == ("FX" if fx else "INDIA")
             and sample["scale"] == (100000 if fx else 100)
             and sample["session"] == paper_goals.session_id(item,at)
             and identity == digest([item["venue"],sample["issuer"]])
             and (not fx or sample["issuer"] == item["symbol"]))
    _require(_key(sample["mapping"]) and _key(sample["registry"])
             and all(_key(stream[k]) for k in ("stream_id","source_id","checkpoint","revision"))
             and _number(stream["published_ms"]) and _number(stream["cursor"])
             and _number(stream["seq"],1) and _number(stream["quote_seq"],1)
             and stream["quote_seq"] <= stream["seq"])
    observed = at - data["primary"]["age_ms"]
    _require(observed <= stream["cursor"] <= at
             and observed + data["primary"]["receipt_lag_ms"] <= stream["published_ms"] <= at)
    expected = candidate_trials.evaluate(sample,peer,trial["source"],trial["account"],code)
    _require(digest(expected) == digest(trial))
    rows = expected["result"]["trials"]
    _require(len(rows) == 13)
    base, = (r for r in rows if r["role"] == "BASELINE")
    move, = (r for r in rows if r["role"] == "SINGLE" and r["grammar"]["confirmation"] == ["MOVE"])
    _require(move["version"] == base["version"] + "_MOVE" and move["without"] == [base["id"]]
             and base["status"] in ("SIGNAL","NO_SIGNAL") and move["status"] in ("SIGNAL","NO_SIGNAL")
             and (move["side"] is None or move["side"] == base["side"]))
    lane = paper_orders.Lane.model_validate(sample["lane"])
    _require(digest(shadow_plan.freeze(sample,item,lane)) == digest(sample["shadow"]))
    return base, move


_ERRORS = (HTTPException, paper_budget.Blocked, ValueError, KeyError, TypeError, IndexError,
           AttributeError, ArithmeticError, OSError, RecursionError)


def challenger(trial, *, trial_code=None):
    """Identify the single fixed challenger without requiring a trade at registration."""
    try:
        _, move = _verified(trial,trial_code=trial_code)
        return dict(id=move["id"],version=move["version"],definition=move["definition"],
                    terms=dict(move["terms"]))
    except _ERRORS:
        raise ValueError("Incompatible validation trial") from None


def _link(key, outcome, trial, base, *, shadow_code=None):
    sample = trial["sample"]
    item, study = sample["cut"]["item"], sample["shadow"]
    code = shadow_review._version() if shadow_code is None else shadow_code
    _require(key == digest([shadow_review.KIND,outcome])
             and outcome["source"] == digest([candidate_trials.KIND,trial])
             and outcome["mode"] == "SHADOW" and outcome["order_authority"] is False
             and _key(code) and outcome["code"] == code
             and outcome["version"] == study["version"] == shadow_plan.VERSION)
    # A parent-level reservation on a related listing is not a reservation
    # for this instrument. Require the original account, decision and key.
    _require(sample["status"] == outcome["original"] == "RESERVED" and sample["parent_reserved"] is True
             and _key(sample["reservation"]) and outcome["reservation"] == sample["reservation"]
             and _key(sample["evaluation"]) and outcome["evaluation"] == sample["evaluation"]
             and outcome["account"] == trial["account"] and outcome["blocked"] is sample["reason"] is None)
    _require(base["status"] == "SIGNAL" and outcome["side"] == base["side"]
             and outcome["venue"] == item["venue"]
             and _key(outcome["quote_digest"]) and _number(outcome["observations"])
             and _number(outcome["last_seq"],sample["stream"]["seq"]+outcome["observations"])
             and all(outcome[k] == sample[k] for k in ("parent","session","symbol","market","scale"))
             and digest(outcome["plan"]) == digest(study["plans"][base["side"]])
             and _number(outcome["recorded_ms"],study["deadline_ms"]+1))
    result = outcome["outcome"]
    _require(result["order_authority"] is False and result["status"] == outcome["status"])
    comparisons = []
    for row in trial["result"]["trials"]:
        status, reason, net = "UNKNOWN",row["reason"],None
        if row["status"] == "SIGNAL":
            _require(row["side"] == base["side"])
            status, reason, net = result["status"],result["reason"],result["net"]
        elif row["status"] == "NO_SIGNAL":
            status, net = "NO_ACTION",0
        comparisons.append(dict(id=row["id"],version=row["version"],status=status,reason=reason,net=net))
    _require(digest(comparisons) == digest(outcome["comparisons"]))


def _stress(outcome):
    result, plan = outcome["outcome"], outcome["plan"]
    net, status = result["net"], result["status"]
    if net is None:
        _require(status in ("UNKNOWN","FILL_FAILURE") and result.get("exit") is None)
        return None
    _require(type(net) is int and result["reason"] in ("STOP","TARGET","TIME"))
    _require(status == ("SHADOW_WIN" if net>0 else "SHADOW_LOSS" if net<0 else "BREAKEVEN"))
    entry, exit_price = result["entry"], result["exit"]
    side = 1 if plan["side"] == "BUY" else -1
    _require(all(_number(v,1) and v<=10**12 and v%plan["tick_size"]==0 for v in (entry,exit_price))
             and side*(entry-plan["stop"]) > 0 and side*(plan["target"]-entry) > plan["slip"]
             and side*(exit_price-entry)-plan["cost"] == net)
    _require(all(_number(result[k],1) for k in ("entry_ms","exit_ms","entry_seq","exit_seq"))
             and plan["decision_ms"]+plan["latency_ms"] <= result["entry_ms"] < plan["expires_ms"]
             and result["entry_ms"] <= result["exit_ms"] <= plan["deadline_ms"]
             and plan["after_seq"] < result["entry_seq"] < result["exit_seq"] <= outcome["last_seq"]
             and _number(outcome["observations"],2))
    risk = abs(entry-plan["stop"])+plan["cost"]
    reward = side*(plan["target"]-entry)-plan["cost"]
    _require(reward*10000 >= risk*plan["min_rr_bps"])
    _require(_number(result["mae"]) and _number(result["mfe"])
             and -result["mae"] <= net+plan["cost"] <= result["mfe"])
    if result["reason"] == "TIME":
        _require(result["exit_ms"] >= plan["close_ms"])
    elif result["reason"] == "STOP":
        _require(result["mae"] >= abs(entry-plan["stop"]))
    else:
        _require(result["mfe"] >= abs(plan["target"]-entry))
    return (plan["cost"]*10000+risk-1)//risk


def project(key, outcome, trial, trial_id, ledger_ok, *, trial_code=None, shadow_code=None):
    """Return one matched pair. No-action and unknown outcomes remain distinct."""
    try:
        _require(type(ledger_ok) is bool)
        base, move = _verified(trial,trial_code=trial_code)
        _require(trial_id == move["id"])
        _link(key,outcome,trial,base,shadow_code=shadow_code)
        stress = _stress(outcome)
        point = agent_points.project(key,outcome,trial)
        row, = agent_points.series([(key,point)],trial_id)
        if stress is None:
            row.update(traded=False, net_bps=None, baseline_bps=None)
        else:
            _require(row["baseline_bps"] is not None and row["net_bps"] is not None)
        stream = trial["sample"]["stream"]
        return dict(row,known_ms=max(stream["published_ms"],stream["cursor"]),shadow=True,
                    cost_bps=stress if stress is not None else 0,ledger_ok=ledger_ok)
    except _ERRORS:
        raise ValueError("Incompatible validation outcome") from None
