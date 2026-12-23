"""Disposable SQLite replay books. No connection to an active paper profile."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from test_research_execution import AT, plan, quote

from research_backend.app import db
from research_backend.app.markets import store
from research_backend.app.markets.contracts import digest
from research_backend.app.research_book import Limits, Request, execute, open_book, reserve, snapshot


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "test.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)


def create(**changes):
    limits = dict(capital_paise=200_000, risk_paise=10_000, loss_limit_paise=10_000)
    return open_book("sim", Limits(**(limits | changes)))


def request(key="a", *, issuer="ONE", sector="Tech", cash=60_000, risk=1500, delta=0, **changes):
    fields = dict(decision_id=key, decision_ms=AT + delta, entry_until_ms=AT + delta + 50,
                  exit_ms=AT + delta + 80, close_ms=AT + delta + 100, stop_paise=9800)
    return Request(plan=plan(**(fields | changes)), issuer=issuer, sector=sector,
                   cash_paise=cash, risk_paise=risk)


def test_race_for_one_slot_cannot_double_reserve():
    create()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda k: reserve("sim", [request(k)]), ("a", "b")))
    state = snapshot("sim")
    assert sorted(r["status"] for r in state["orders"].values()) == ["REJECTED", "RESERVED"]
    assert (state["held_paise"], state["risk_paise"], state["attempts"]) == (60_000, 1500, 1)


def test_simultaneous_ranking_capacity_reasons_and_atomic_rollback():
    create(slots=3)
    high = request("z", score=10)
    batch = [request("a"), request("b", issuer="TWO"), request("c", sector="Other", issuer="THREE", cash=150_000),
             request("d", sector="Other", issuer="FOUR", risk=9000), high]
    state = reserve("sim", batch)
    assert reserve("sim", list(reversed(batch))) == state
    assert [state["orders"][k]["reason"] for k in "zabcd"] == [
        None, "ISSUER_LIMIT", "SECTOR_LIMIT", "CASH_LIMIT", "RISK_LIMIT",
    ]
    with pytest.raises(HTTPException):
        reserve("sim", [request("x", score=12, issuer="TWO", sector="Energy"), high])
    assert snapshot("sim") == state


def test_partial_retry_replay_cash_drawdown_and_receipt_chain():
    create()
    reserve("sim", [request()])
    quotes = [quote(5, ask_qty=2)]
    partial = execute("sim", "a", quotes, through_ms=AT + 5)
    assert execute("sim", "a", quotes, through_ms=AT + 5) == snapshot("sim") == partial
    assert partial["orders"]["a"]["open_qty"] == 2
    # 6 brokerage + 1 exchange + 1 GST + 1 stamp duty, in paise.
    assert partial["cash_paise"] == 200_000 - 20_000 - 9
    assert partial["drawdown_paise"] == 29 and partial["open_risk_paise"] == 380
    with pytest.raises(HTTPException):
        execute("sim", "a", [quote(5, ask_qty=3)], through_ms=AT + 6)
    assert snapshot("sim") == partial

    quotes += [quote(10), quote(80, bid_paise=10100, ask_paise=10110)]
    final = execute("sim", "a", quotes)
    assert final == snapshot("sim") == execute("sim", "a", quotes)
    fills = final["orders"]["a"]["fills"]
    fees = sum(sum(f["fees_paise"].values()) for f in fills)
    assert [f["quantity"] for f in fills] == [2, 3, 5]
    assert final["cash_paise"] == 200_000 + 500 - fees
    assert final["fees_paise"] == fees and final["held_paise"] == 0
    assert final["max_drawdown_paise"] == 72
    previous = None
    for row in db.rows("SELECT * FROM desk_report ORDER BY rowid"):
        payload = json.loads(row["payload"])
        assert payload["previous"] == previous
        previous = digest([row["kind"], payload])
        assert row["id"] == previous
    assert final["head"] == previous and final["event_count"] == 4


@pytest.mark.parametrize("cash,risk", [(50_000, 1500), (60_000, 1000)])
def test_fill_rechecks_fees_and_risk_before_committing(cash, risk):
    create()
    state = reserve("sim", [request(cash=cash, risk=risk)])
    with pytest.raises(HTTPException) as exc:
        execute("sim", "a", [quote(5)])
    assert exc.value.detail == "Fill exceeds reservation"
    assert snapshot("sim") == state


def test_stale_marks_and_unresolved_cover_survive_replay():
    create(slots=2, max_age_ms=5)
    reserve("sim", [request(side="SELL", short_status="ELIGIBLE", stop_paise=10200, force_ms=AT + 60)])
    quotes = [quote(5)]
    execute("sim", "a", quotes, through_ms=AT + 5)
    stale = reserve("sim", [request("b", issuer="TWO", sector="Energy", delta=11)])
    assert stale["equity_paise"] is None and stale["orders"]["b"]["reason"] == "STALE_MARK"
    assert snapshot("sim") == stale
    result = execute("sim", "a", [*quotes, quote(60, ask_qty=2)])
    assert result["orders"]["a"]["open_qty"] == 3
    assert result["orders"]["a"]["net_paise"] is None
    assert "UNRESOLVED_CLOSE" in snapshot("sim")["locks"]
    later = reserve("sim", [request("c", delta=101)])
    assert later["orders"]["c"]["status"] == "REJECTED"
    assert later["orders"]["a"]["stop_paise"] == 10200


def test_gap_realizes_loss_lock_and_allows_exit():
    create(loss_limit_paise=1500)
    reserve("sim", [request()])
    result = execute("sim", "a", [quote(5), quote(40, bid_paise=9400)])
    assert result["orders"]["a"]["status"] == "SETTLED"
    assert result["loss_locked"] and result["cash_paise"] < 197_000
    assert reserve("sim", [request("b", delta=101)])["orders"]["b"]["reason"] == "LOSS_LIMIT"


def test_bulk_and_incremental_replays_keep_loss_lock_during_stop_latency():
    limits = Limits(capital_paise=200_000, risk_paise=10_000, loss_limit_paise=1500)
    for book in ("bulk", "incremental"):
        open_book(book, limits)
        reserve(book, [request(latency_ms=5)])
    # The stop triggers at 40 but latency defers the sale until the bid recovers.
    quotes = [quote(5), quote(40, bid_paise=9400), quote(45, bid_paise=10100, ask_paise=10110)]
    bulk = execute("bulk", "a", quotes)
    for n, update in enumerate(quotes[:-1], 1):
        execute("incremental", "a", quotes[:n], through_ms=update.at_ms)
    execute("incremental", "a", quotes)
    incremental = snapshot("incremental")
    assert bulk == snapshot("bulk")
    assert bulk["cash_paise"] > 200_000
    assert bulk["max_drawdown_paise"] > 3000
    assert bulk["loss_locked"] and bulk["locks"] == ["LOSS_LIMIT"]
    for key in ("cash_paise", "fees_paise", "max_drawdown_paise", "loss_locked", "locks", "orders"):
        assert bulk[key] == incremental[key]


def test_attempt_counter_survives_cancel_and_reopen():
    create(max_attempts=1)
    reserve("sim", [request(cancel_ms=AT + 20)])
    assert execute("sim", "a", [])["orders"]["a"]["status"] == "CANCELLED"
    assert reserve("sim", [request("b", delta=101)])["orders"]["b"]["reason"] == "ATTEMPT_LIMIT"
