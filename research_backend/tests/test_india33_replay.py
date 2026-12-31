from dataclasses import replace

import pytest

from research_backend.app.india33.market import Fact, Quota, example, routes, shortlist
from research_backend.app.india33.replay import Observation, fixture, replay


def test_stop_quote_triggers_before_later_execution():
    plan, path, cal, universe = fixture()
    result = replay(plan, path, cal, universe)
    assert result["outcome"] == "stop"
    assert result["summary"]["held"] == 0
    assert result["summary"]["outstanding"] == 59435
    assert result["summary"]["locked"] == 60070
    assert result["summary"]["loss"] == 595
    cleared = replay(plan, path, cal, universe, confirmed_payment=("confirmation", plan.due + 86400000, 59435))
    assert cleared["summary"]["locked"] == 0
    assert cleared["summary"]["cash"] == 99405
    assert cleared["deadline"] == result["deadline"]
    assert replay(*fixture("time"))["outcome"] == "timer"
    with pytest.raises(ValueError):
        replay(plan, path, cal, universe, confirmed_payment=("early", plan.close + 1, 59435))


def test_stale_bid_and_missing_peer():
    p, path, c, u = fixture()
    path[1] = replace(path[1], quote=replace(path[1].quote, ask=None))
    assert replay(p, path, c, u)["outcome"] == "stop"
    bad = replace(path[2], quote=replace(path[2].quote, generation=3))
    unresolved = replay(p, path[:2] + [bad], c, u)
    assert unresolved["summary"]["held"] == 1
    assert unresolved["summary"]["reports"]["one"]["breach"]
    assert unresolved["notes"] == ["unavailable protective bid"]
    blocked = replay(p, path, c, u + (replace(u[0], issuer="Other", key="OTHER"),))
    assert blocked["summary"]["locked"] == 0
    assert replay(p, [replace(path[0], continuous=False)], c, u)["summary"]["locked"] > 0


def test_target_gap_and_timer():
    p, path, c, u = fixture()
    t = p.opening.decision
    path[1] = Observation(t + 1003, example(t + 1000, ask=61205, listing=u[0]))
    path[2] = Observation(t + 1103, example(t + 1100, ask=61215, listing=u[0]))
    assert replay(p, path, c, u)["outcome"] == "target"
    path[2] = Observation(t + 1103, example(t + 1100, ask=59405, listing=u[0]))
    assert replay(p, path, c, u)["outcome"] == "stop"
    with pytest.raises(ValueError):
        replay(p, list(reversed(path)), c, u)


def test_rolling_budget_and_frozen_shortlist():
    q = Quota()
    assert q.take(0, 45) and not q.take(1, 1)
    assert q.take(1, 5, True) and not q.take(1, 1, True)
    assert q.take(1000, 1)
    quote = example(1000)
    listing = quote.listing
    alt = replace(listing, key="BSE", venue="BSE")
    b = replace(quote, listing=alt, ref="alternate")
    assert routes({listing.key: quote, alt.key: b}, {listing.key: 12, alt.key: 1})[listing.issuer] == b
    facts = [Fact(listing.key, listing, 1, 2), Fact(alt.key, alt, 3, 4)]
    history = {listing.key: [Fact(f"{i:02}", (100, 10, 3, 2, 3), i, i + 1) for i in range(20)]}
    assert shortlist(facts, history, 100, 10) == ([listing.key], {alt.key: "incomplete history"})
    assert shortlist(facts, history, 20, 10)[0] == []


def test_gap_at_close_preserves_ambiguous_reservation_without_late_fill():
    p, path, c, u = fixture()
    for when in (p.opening.expiry + 20, p.close, p.close + 1):
        observation = replace(path[0], at=when, continuous=False)
        result = replay(p, [observation], c, u)
        assert result["outcome"] == "unknown entry path"
        assert result["summary"]["locked"] == 60170
        assert result["summary"]["held"] == 0
    result = replay(p, [replace(path[0], at=p.close)], c, u)
    assert result["outcome"] == "no eligible ask"
    assert result["summary"]["locked"] == 0


@pytest.mark.parametrize("flag", [dict(continuous="unknown"), dict(continuous=1), dict(veto=None), dict(veto=0)])
def test_unknown_entry_controls_keep_reservation(flag):
    p, path, c, u = fixture()
    path[0] = replace(path[0], **flag)
    result = replay(p, path, c, u)
    assert result["outcome"] == "unknown entry path"
    assert result["summary"]["locked"] == 60170
    assert not any(e["kind"] == "buy" for e in result["journal"])


@pytest.mark.parametrize("flag", [dict(veto=True), dict(continuous=False)])
def test_mandatory_exit_overrides_target_even_above_limit(flag):
    p, path, c, u = fixture()
    t = p.opening.decision
    path[1] = Observation(t + 1003, example(t + 1000, ask=61205, listing=u[0]))
    path[2] = Observation(t + 1103, example(t + 1100, ask=61215, listing=u[0]), **flag)
    interrupted = replay(p, path[:3], c, u)
    assert interrupted["trigger"] == ("mandatory", t + 1103)
    assert interrupted["summary"]["held"] == 1
    later = Observation(t + 1203, example(t + 1200, ask=61000, listing=u[0]))
    sold = replay(p, path[:3] + [later], c, u)
    assert sold["outcome"] == "mandatory" and not sold["summary"]["held"]


@pytest.mark.parametrize("ask", [59500, 61205])
def test_old_bid_cannot_trigger_new_position(ask):
    p, path, c, u = fixture()
    t = p.opening.decision
    path[1] = Observation(t + 1003, example(t + 5, ask=ask, listing=u[0]))
    path[2] = Observation(t + 1103, example(t + 1100, ask=61215, listing=u[0]))
    result = replay(p, path[:3], c, u)
    assert result["trigger"] == ("timer", p.due)
    assert any(e["at"] == t + 1103 and e["kind"] == "trigger" for e in result["journal"])
    assert result["summary"]["held"] == 1
    assert all(e["at"] != t + 1003 for e in result["journal"] if e["kind"] == "trigger")


def test_replay_binds_nondefault_session_for_entry_and_protection():
    p, path, c, u = fixture()
    original = path.copy()
    p = replace(p, opening=replace(p.opening, session="custom"))
    path = [replace(e, quote=replace(e.quote, session="custom")) for e in path]
    assert replay(p, path, c, u)["outcome"] == "stop"
    assert replay(p, original, c, u)["outcome"].startswith("entry declined")
    wrong = replay(p, [path[0], *original[1:]], c, u)
    assert wrong["summary"]["held"] == 1 and wrong["summary"]["locked"] > 0


def test_confirmation_needs_existing_sale():
    p, path, c, u = fixture()
    with pytest.raises(ValueError, match="no sale"):
        replay(p, path[:1], c, u, confirmed_payment=("payment", p.due + 86400000, 59435))
