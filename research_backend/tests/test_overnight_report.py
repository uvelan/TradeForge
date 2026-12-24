# research_backend/tests/test_overnight_report.py
import json
import pytest
import scripts.overnight_report as mod
from scripts.overnight_report import ARMS, MODELS, build_report, markdown, reliability

def _session(**over):
    books = {a: {"state": {"positions": {}, "pending": {}, "episodes": [],
                           "account": {"portfolio": f"fx_comparison_{a}", "_tok": f"sec-{a}"}},
                 "events": [], "worst_drawdown": 0, "actions": [], "_priv": "hide"} for a in ARMS}
    s = {"version": 3, "diagnostic_only": True, "order_authority": False,
         "started_ms": 1700000000000, "updated_ms": 1700003600000, "end_ms": 1700007200000,
         "status": "STOPPED", "reconciled": True, "books": books, "reviews": {}, "_secret": "TOP_SECRET"}
    s.update(over)
    return s

def test_mixed_outcomes_ranking_provisional_and_markdown():
    s = _session(status="MONITORING")
    s["books"]["A"]["state"]["episodes"] = [{"native_net": 120}, {"native_net": -20}]
    s["books"]["A"]["worst_drawdown"] = 55
    s["books"]["B"]["state"]["episodes"] = [{"native_net": 250}]
    s["books"]["B"]["state"]["positions"] = {"EURUSD": {"qty": 1}}
    s["books"]["C"]["state"]["pending"] = {"p1": {"id": 1}}
    s["books"]["D"]["state"]["episodes"] = [{"native_net": -40}]
    s["books"]["D"]["events"] = [
        {"status": "REJECTED", "reason": "risk_limit", "at": 1700000100000},
        {"status": "BLOCKED", "reason": "API_KEY=leak here", "at": 1700000200000},
        {"status": "INFO", "reason": None, "at": 1700000300000},
    ]
    s["books"]["D"]["actions"] = [{"action": "RESERVE", "result": {"status": "OK"}},
                                   {"action": "FILL", "result": {"status": "FILLED"}}]
    s["reviews"] = {"r1": {"at": 1700000100000,
        "ml": {"verdict": "PASS", "reason": "ok", "finished_ms": 1700000100500},
        "gemma": {"verdict": "SKIP", "reason": "high_spread", "finished_ms": 1700000100600},
        "bonsai": {"verdict": "SKIP", "reason": "ok", "finished_ms": 1700000100700, "error": "SECRET_ERR"},
        "quant": {"verdict": "SKIP", "reason": "quote expired", "finished_ms": 1700000100800}}}
    rep = build_report(s)
    dump = json.dumps(rep)
    md = markdown(rep)
    assert rep["provisional"] is True and set(rep["provisional_reasons"]) == {
        "status_not_stopped", "open_positions", "pending_orders"}
    assert rep["ranking"] == ["B", "A", "D"] and rep["diagnostic_only"] is True and rep["order_authority"] is False
    row_a = next(r for r in rep["rows"] if r["arm"] == "A")
    assert set(row_a) == {"arm", "closed", "open", "pending", "wins", "net_cents", "drawdown_cents"}
    assert row_a == {"arm": "A", "closed": 2, "open": 0, "pending": 0, "wins": 1, "net_cents": 100, "drawdown_cents": 55}
    assert rep["rejected_reasons"] == {"risk_limit": 1, "unclassified": 1}
    assert rep["reviews"]["models"] == {
        "ml": {"pass": 1, "veto": 0, "unavailable": 0, "expired": 0},
        "gemma": {"pass": 0, "veto": 1, "unavailable": 0, "expired": 0},
        "bonsai": {"pass": 0, "veto": 0, "unavailable": 1, "expired": 0},
        "quant": {"pass": 0, "veto": 0, "unavailable": 0, "expired": 1}}
    for leak in ("TOP_SECRET", "SECRET_ERR", "API_KEY=leak", "sec-A", "_priv"):
        assert leak not in dump and leak not in md
    assert "[PROVISIONAL]" in md and "No promise of edge" in md

def test_isolation_strict_types_and_no_order_methods():
    for name in ("place_order", "submit_order", "send_order", "cancel_order"):
        assert not hasattr(mod, name)
    for bad in (
        _session(version=True), _session(diagnostic_only=1), _session(order_authority=0),
        _session(started_ms=True), _session(updated_ms=1), _session(status="LIVE"),
        _session(reconciled=1), {"version": 3},
    ):
        with pytest.raises(ValueError):
            build_report(bad)
    s = _session()
    s["books"]["B"]["state"]["account"]["portfolio"] = "fx_comparison_A"
    with pytest.raises(ValueError):
        build_report(s)
    s = _session(); del s["books"]["L"]
    with pytest.raises(ValueError):
        build_report(s)
    s = _session(); s["books"]["A"]["state"]["episodes"] = [{"native_net": True}]
    with pytest.raises(ValueError):
        build_report(s)
    s = _session(); s["books"]["A"]["worst_drawdown"] = False
    with pytest.raises(ValueError):
        build_report(s)
    s = _session(); s["reviews"] = {"r": {"at": 10, "ml": {"verdict": "PASS", "reason": "", "finished_ms": 9}}}
    with pytest.raises(ValueError):
        build_report(s)

def test_reliability_shrinkage_and_future_boundaries():
    assert reliability(None, 1700004000000) == {m: 0.25 for m in MODELS}
    with pytest.raises(ValueError):
        reliability(None, True)
    p = _session()
    p["books"]["B"]["state"]["episodes"] = [{"native_net": 10}] * 4
    p["books"]["E"]["state"]["episodes"] = [{"native_net": -10}] * 4
    w = reliability(p, p["updated_ms"] + 1)
    assert set(w) == set(MODELS) and abs(sum(w.values()) - 1.0) < 1e-9
    assert all(isinstance(v, float) and v > 0.0 for v in w.values())
    assert w["ml"] > w["bonsai"] == w["quant"] > w["gemma"]
    eq = {m: 0.25 for m in MODELS}
    assert reliability(p, p["updated_ms"]) == eq
    assert reliability(p, p["updated_ms"] - 1) == eq
    p_unrec = _session(reconciled=False); p_unrec["books"]["B"]["state"]["episodes"] = [{"native_net": 10}] * 4
    assert reliability(p_unrec, p["updated_ms"] + 1) == eq
    p_open = _session(); p_open["books"]["B"]["state"]["positions"] = {"EURUSD": {}}
    assert reliability(p_open, p["updated_ms"] + 1) == eq
    p_run = _session(status="DRAINING"); p_run["books"]["B"]["state"]["episodes"] = [{"native_net": 10}] * 4
    assert reliability(p_run, p["updated_ms"] + 1) == eq
    p_fut = _session(); p_fut["books"]["B"]["state"]["episodes"] = [{"native_net": 10}] * 4
    p_fut["books"]["A"]["events"] = [{"status": "INFO", "reason": None, "at": p["updated_ms"] + 10}]
    assert reliability(p_fut, p["updated_ms"] + 5) == eq
