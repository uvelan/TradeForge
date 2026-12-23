"""Synthetic LOTS checks in a private store. No broker or external provider."""

import pytest
from test_holdings import BAR, INVEST, NOW, SWING, post, start

from research_backend.app import db, holdings, invest_rebalance, investment
from research_backend.app.markets import providers, safety, store


def test_rebalance_keeps_thesis_benchmark_and_cost_adjusted_exposures():
    report = investment.example()
    proposal = report["proposal"]
    first, second = proposal["rows"]
    research = report["study"]
    assert all(r["thesis"] and r["counterevidence"] and r["review"] == "2026-06-30" for r in research["rows"])
    assert research["benchmark"]["basis"] == "TOTAL_RETURN"
    assert report["performance"]["name"] == research["benchmark"]["name"]
    assert [p["benchmark"] for p in report["performance"]["points"]] == [10_000, 10_045]
    assert report["performance"]["excess_bps"] == 50

    # Five ALPHA sales at 10500 and 25 BRAVO purchases at 8000.
    # Each fee is 100 paise plus 15 basis points rounded up.
    assert (first["action"], first["notional"], first["fee"]) == ("REDUCE", 52_500, 179)
    assert (second["action"], second["notional"], second["fee"]) == ("ADD", 200_000, 400)
    before, after = proposal["before"], proposal["after"]
    assert (before["invested"], before["invested_bps"]) == (210_000, 2081)
    assert (after["invested"], after["invested_bps"]) == (357_500, 3544)
    assert after["sectors"] == [{"sector": "COMPONENTS", "value": 357_500, "bps": 3544}]
    assert [(r["before_bps"], r["after_bps"]) for r in (first, second)] == [(2081, 1562), (0, 1983)]
    assert after["nav"] == before["nav"] - 579
    assert after["available"] == before["available"] - 200_400
    assert after["unsettled"] == 52_321
    assert {"action": "EXIT", "reason": "POSITIVE_TARGET"} in first["alternatives"]
    assert {"action": "REDUCE", "reason": "NO_POSITION"} in second["alternatives"]

    blocked = investment.example(concentrated=True)["proposal"]
    assert blocked["status"] == "BLOCKED" and not blocked["executable"]
    assert set(blocked["reasons"]) == {"ISSUER_LIMIT", "SECTOR_LIMIT"}
    assert blocked["before"] == before
    assert blocked["after"]["nav"] == before["nav"] - 179 - 640
    assert not proposal["order_authority"] and not blocked["order_authority"]


def test_one_paisa_fee_pushes_exact_target_over_issuer_limit():
    row = dict(issuer="TEST", sector="Components", price=100, quantity=0, target_bps=5000, eligible=True)
    policy = dict(issuer_bps=5000, sector_bps=10_000, invested_bps=10_000, turnover_bps=10_000,
                  threshold_bps=0, fee_bps=0, fixed_fee=0)
    balances = dict(cash=1000, available=1000, unsettled=0)
    clean = invest_rebalance.propose([row], **balances, policy=policy)
    charged = invest_rebalance.propose([row], **balances, policy=dict(policy, fixed_fee=1))
    assert clean["status"] == "PROPOSED" and clean["rows"][0]["after_bps"] == 5000
    assert charged["status"] == "BLOCKED" and charged["reasons"] == ["ISSUER_LIMIT"]
    assert charged["rows"][0]["after_bps"] == 5006
    assert clean["before"] == charged["before"]
    assert row["quantity"] == 0


def test_intraday_reset_preserves_both_horizons_before_overnight_gap(tmp_path, monkeypatch):
    private = tmp_path / "lots.sqlite3"
    monkeypatch.setattr(db, "DATABASE", private)
    monkeypatch.setattr(providers, "now", lambda: NOW)
    for name in ("env", "client", "read"):
        monkeypatch.setattr(providers, name, lambda *_: pytest.fail("Unexpected provider access"))
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    start()
    post("SIGNAL", 21, **dict(SWING, fee=3))
    post("SIGNAL", 21, **dict(INVEST, fee=1))
    held = post("SESSION", 22, **BAR)
    assert {p["horizon"] for p in held["positions"]} == {"SWING", "INVEST"}
    assert db.DATABASE == private
    safety.emergency()
    assert db.one("SELECT payload FROM desk_policy WHERE key='paper_stop'")
    assert safety.reset() == {"locked": False}
    assert db.one("SELECT payload FROM desk_policy WHERE key='paper_stop'") is None
    assert holdings.current("user") == held

    # A gap below the 99 stop exits only the swing lot at the 90 open.
    after = post("SESSION", 23, **dict(BAR, open=90, low=85, high=95, close=92, exit_fee=2))
    sale, = after["history"][-1]["effects"]
    assert (sale["reason"], sale["price"], sale["basis"]) == ("STOP_GAP", 90, 423)
    assert (sale["amount"], sale["realized"]) == (358, -65)
    remaining, = after["positions"]
    assert remaining["horizon"] == "INVEST" and remaining["unrealized"] == -53
    assert remaining["lots"] == next(p["lots"] for p in held["positions"] if p["horizon"] == "INVEST")
    cash = after["cash"][0]
    assert (cash["fees"], cash["unsettled"], cash["realized"]) == (6, 358, -65)
