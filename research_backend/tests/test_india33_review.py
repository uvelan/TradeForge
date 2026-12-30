"""Review counterexamples against integrated replay."""

from dataclasses import replace
from itertools import permutations

import pytest

from research_backend.app.india33.market import Fact, asof
from research_backend.app.india33.replay import fixture, replay


def test_conflicting_heads_in_any_order():
    a = Fact("earnings", 10, 30, 40)
    for seq in permutations((a, replace(a, value=20), replace(a, revision=1, value=30, received=90))):
        with pytest.raises(ValueError, match="conflicting"):
            asof(seq, 100)


def test_intraday_requires_later_trade_and_explicit_bar():
    plan, path, cal, universe = fixture()
    stale = replace(path[0].quote, trade=plan.opening.decision - 1)
    path[0] = replace(path[0], quote=stale)
    assert replay(plan, path, cal, universe)["outcome"].startswith("entry declined")
    for bar in [None, plan.opening.decision - 45000]:
        with pytest.raises(ValueError, match="window"):
            replay(replace(plan, bar_end=bar), path, cal, universe)


def test_timer_independent_of_quote_and_unpriced_deadline():
    plan, path, cal, universe = fixture("time")
    result = replay(plan, [path[0], path[-1]], cal, universe)
    assert result["trigger"] == ("timer", plan.due) and result["outcome"] == "timer"
    missed = replay(plan, path[:1], cal, universe)
    assert missed["trigger"] == ("timer", plan.due)
    assert missed["summary"]["held"] == 1 and missed["summary"]["nav"] is None
    assert missed["summary"]["locked"] > 0


def test_uncertainty_straddling_sale_latency():
    p, events, c, u = fixture()
    trigger = events[1].at
    quote = events[2].quote
    bid = replace(quote.bid, at=trigger + 10, received=trigger + 25)
    delayed = replace(events[2], quote=replace(quote, error=2, bid=bid))
    r = replay(p, events[:2] + [delayed], c, u)
    assert r["summary"]["held"] == 1


def test_replay_capacity_never_borrows_gains():
    from types import SimpleNamespace

    from research_backend.app.india33.study_replay import _account

    units = tuple((n * 90000, n * 90000 + 5000) for n in range(200))
    parents = [SimpleNamespace(decision_ms=t, end_ms=t + 1000) for t, _ in units]
    panel = SimpleNamespace(plan=SimpleNamespace(horizon="intraday"), units=units, parents=parents)
    evidence = [
        dict(parent=i, ask=49000, spread=5, bid_move=700 if i < 90 else -700, fill=True, unpriced=False)
        for i in range(len(units))
    ]
    _, acct = _account(panel, evidence, "control", "control")
    assert acct["ending_paise"] > 49000
    assert acct["records"][-1]["status"] == "blocked"
    panel.plan.horizon = "ownership"
    _, acct = _account(panel, evidence, "control", "control")
    assert acct["turnover_paise"] == 0


def test_nonfixture_ledger_rejected(tmp_path, monkeypatch):
    import tempfile

    from research_backend.app.india33.ledger import Ledger

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "only"))
    path = tmp_path / "no.india33.sqlite"
    with pytest.raises(ValueError):
        Ledger(path)
    assert not path.exists()


def test_read_only_recovery_rehearsal(tmp_path):
    """Import a verified fixture journal, snapshot for comparison, never overwrite a source."""
    import sqlite3
    from contextlib import closing

    from research_backend.app.india33.ledger import Ledger

    original = replay(*fixture())
    target = tmp_path / "restored.india33.sqlite"
    with Ledger() as source:
        for event in original["journal"]:
            source.apply(event["id"], event["kind"], event["at"], **event["fields"])
        assert source.snapshot() == original["summary"]
        with closing(sqlite3.connect(target)) as archived:
            source.db.backup(archived)
    with Ledger(target) as restored:
        assert restored.snapshot() == original["summary"]
        assert restored.journal() == original["journal"]
        assert restored.snapshot()["locked"] > 0


def test_reviewed_issuer_uses_frozen_grid_and_real_replay_triggers():
    from research_backend.app.india33.workbench import build

    for result in build()["runs"].values():
        for arm in result["arms"].values():
            assert arm["journal"][0]["fields"]["tick"] == 5
            assert all((e["fields"].get("price") or 0) % 5 == 0 for e in arm["journal"])
