"""Counterexamples for the synthetic cash replay. All numbers are paise or UTC ms."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from research_backend.app.india33.ledger import Denied, Ledger, Policy, demo

T = 1_767_240_000_000  # 2026-01-01 09:30 IST
DAY = 86_400_000
KEYS = dict(issuer="I", instrument="ITC", venue="NSE", generation=1)


def plan(**changes):
    return dict(
        dict(
            **KEYS,
            lot="a",
            sector="S",
            limit=60000,
            stop=55000,
            target=62000,
            tick=1,
            entry_fee=0,
            exit_fee=0,
            expires=T + 80,
            due=T + 1000,
            latency=1,
            session="2026-01-01",
            horizon="swing",
        ),
        **changes,
    )


def buy(book, **changes):
    book.apply("reserve", "reserve", T, **plan(**changes))
    return book.apply("buy", "buy", T + 5, lot="a", price=60000, observed=T + 2, received=T + 3, quote="q1", **KEYS)


def commit(book, quantity=1, reason="mandatory", price=50000):
    book.apply("barrier", "trigger", T + 10, lot="a", reason=reason, price=price, quote="q2")
    book.apply("dispatch", "commit", T + 11, lot="a", intent="i", quantity=quantity)


def sale(**changes):
    return dict(
        dict(
            **KEYS,
            lot="a",
            intent="i",
            execution="e",
            quantity=1,
            price=50000,
            sale_fee=0,
            executed=T + 20,
            observed=T + 15,
            received=T + 16,
            quote="q3",
            clears="2026-01-03",
        ),
        **changes,
    )


def test_admission_race_policy_and_expiry(tmp_path):
    path = tmp_path / "race.india33.sqlite"

    def attempt(venue):
        with Ledger(path) as b:
            try:
                b.apply(venue, "reserve", T, **plan(venue=venue))
                return 1
            except Denied:
                return 0

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, ("NSE", "BSE"))) == 1
    with Ledger(path) as b:
        assert b.snapshot()["locked"] == 60000
        with pytest.raises(Denied):
            b.apply("timeout", "cancel", T + 100, lot="a", definitive=False)
        b.apply("final", "cancel", T + 101, lot="a", definitive=True)
        assert b.snapshot()["locked"] == 0
    with pytest.raises(Denied):
        Ledger(path, Policy(trial="another"))
    for args in ({"account": "native"}, {"opening": 200000}, {"sessions": ""}, {"slots": True}):
        with pytest.raises(Denied):
            Policy(**args)


@pytest.mark.parametrize(
    "changes",
    [{"price": 60001}, {"generation": 0}, {"venue": "BSE"}, {"observed": T}, {"received": T + 5}, {"price": True}],
)
def test_invalid_execution_cannot_fill(changes):
    with Ledger() as b:
        b.apply("reserve", "reserve", T, **plan())
        evidence = dict(dict(**KEYS, lot="a", price=60000, observed=T + 2, received=T + 3, quote="q1"), **changes)
        with pytest.raises(Denied):
            b.apply("buy", "buy", T + 5, **evidence)
        assert b.snapshot()["cash"] == 100000
        assert b.snapshot()["held"] == 0


def test_fenced_lost_ack_close_late_receipt_duplicate_conflict(tmp_path):
    path = tmp_path / "restart.india33.sqlite"
    with Ledger(path) as b:
        buy(b, horizon="intraday")
        commit(b, reason="target", price=62000)
        b.apply("timer", "trigger", T + 1000, lot="a", reason="timer", quote="clock", price=None)
        frozen = b.apply("close", "deadline", T + 1000, lot="a")["reports"]
    with Ledger(path) as b:
        assert b.snapshot()["available"] == 0
        with pytest.raises(Denied):
            b.apply("second", "commit", T + DAY, lot="a", intent="j", quantity=1)
        with pytest.raises(Denied):
            b.apply(
                "roll",
                "sell",
                T + DAY,
                **sale(price=63000, executed=T + DAY, observed=T + DAY - 5, received=T + DAY - 4),
            )
        evidence = sale(price=63000, sale_fee=3)
        first = b.apply("ack", "sell", T + DAY, **evidence)
        assert first == b.apply("ack", "sell", T + DAY, **evidence)
        assert b.apply("late", "sell", T + DAY, **evidence)["outstanding"] == 62997
        assert b.snapshot()["reports"] == frozen
        assert b.apply("conflict", "sell", T + DAY, **sale(price=65000))["disputes"]
        assert b.snapshot()["held"] == 0


def test_split_partial_cancel_and_fractional_basis(tmp_path):
    path = tmp_path / "actions.india33.sqlite"
    with Ledger(path) as b:
        buy(b)
        b.apply("split", "split", T + 6, lot="a", new=2, old=1, tick=1)
    with Ledger(path) as b:
        commit(b, 2)
        s = b.apply("part", "sell", T + 20, **sale(price=30000))
        lot = s["lots"]["a"]
        assert (lot["basis"], lot["stop"], lot["held"], s["locked"]) == (30000, 27500, 1, 60000)
        assert s["available"] == 0
        with pytest.raises(Denied):
            b.apply("lost", "release", T + 21, lot="a", intent="i", cumulative=1, definitive=False)
        assert (
            b.apply("cancel", "release", T + 22, lot="a", intent="i", cumulative=1, definitive=True)["available"] == 1
        )
    with Ledger() as b:
        buy(b)
        s = b.apply("reverse", "split", T + 6, lot="a", new=1, old=2, tick=1)
        assert s["available"] == 0 and s["locked"] == 60000
        assert s["fractions"]["reverse"]["basis"] == 60000


def test_credit_partial_restart_and_carry(tmp_path):
    path = tmp_path / "claim.india33.sqlite"
    with Ledger(path) as b:
        buy(b)
        commit(b)
        b.apply("sale", "sell", T + 20, **sale())
        with pytest.raises(Denied):
            b.apply("early", "payment", T + DAY, execution="e", amount=50000)
        for _ in range(2):
            s = b.apply("payment1", "payment", T + 2 * DAY, execution="e", amount=20000)
            assert (s["cash"], s["outstanding"], s["locked"]) == (60000, 30000, 60000)
    with Ledger(path) as b:
        other = plan(lot="b", issuer="B", session="2026-01-03", expires=T + 2 * DAY + 80, due=T + 2 * DAY + 1000)
        with pytest.raises(Denied):
            b.apply("buy2", "reserve", T + 2 * DAY, **other)
        s = b.apply("payment2", "payment", T + 2 * DAY, execution="e", amount=30000)
        assert (s["locked"], s["capacity"], s["cash"]) == (0, 90000, 90000)
        with pytest.raises(Denied):
            b.apply("expensive", "reserve", T + 2 * DAY, **dict(other, limit=90001, target=95000))
        b.apply("ok", "reserve", T + 2 * DAY, **other)


@pytest.mark.parametrize("fee,net", [(0, 100), (100, 0), (200, -100)])
def test_signed_proceeds_after_missing_price(fee, net):
    with Ledger() as b:
        buy(b)
        commit(b)
        s = b.apply("sale", "sell", T + 20, **sale(price=None, sale_fee=None))
        assert s["held"] == 0 and s["locked"] == 60000 and s["nav"] is None
        s = b.apply("priced", "price", T + 21, execution="e", gross=100, fees=fee, supersedes=None)
        assert s["outstanding"] == net and bool(s["locked"]) == bool(net)
        if net:
            s = b.apply("settled", "payment", T + 2 * DAY, execution="e", amount=net)
            assert s["cash"] == 40000 + net
        if fee == 0:
            for _ in range(2):
                s = b.apply("revision", "price", T + 2 * DAY, execution="e", gross=100, fees=200, supersedes="priced")
                assert s["locked"] == 60000 and s["outstanding"] == -200 and s["loss"] == 60100
            assert b.apply("debit", "payment", T + 2 * DAY + 1, execution="e", amount=-200)["locked"] == 0


def test_demo_is_deterministic():
    assert demo() == demo()


def test_profit_cannot_buy_a_second_slot_even_after_partial_credit(tmp_path):
    path = tmp_path / "gain.india33.sqlite"
    with Ledger(path) as b:
        buy(b)
        commit(b)
        b.apply("profit", "sell", T + 20, **sale(price=160000))
        s = b.apply("paid", "payment", T + 2 * DAY, execution="e", amount=160000)
        assert (s["cash"], s["capacity"]) == (200000, 100000)
        t = T + 2 * DAY
        ids = dict(KEYS, issuer="II", venue="BSE")
        b.apply("new", "reserve", t, **plan(**ids, lot="b", session="2026-01-03", expires=t + 80, due=t + 1000))
        b.apply("next", "buy", t + 5, **ids, lot="b", price=60000, observed=t + 2, received=t + 3, quote="q4")
        b.apply("stop", "trigger", t + 10, lot="b", price=55000, reason="stop", quote="q5")
        b.apply("exit", "commit", t + 11, lot="b", intent="j", quantity=1)
        b.apply(
            "stop-sale",
            "sell",
            t + 20,
            **sale(
                **ids,
                lot="b",
                intent="j",
                execution="f",
                observed=t + 15,
                received=t + 16,
                executed=t + 20,
                quote="q6",
                price=80000,
                clears="2026-01-05",
            ),
        )
        s = b.apply("part", "payment", T + 4 * DAY, execution="f", amount=60000)
        assert s["cash"] == 200000 and s["locked"] == 60000
    with Ledger(path) as b:
        with pytest.raises(Denied, match="occupied"):
            b.apply(
                "third",
                "reserve",
                T + 4 * DAY,
                **plan(
                    lot="c",
                    issuer="III",
                    limit=50000,
                    stop=45000,
                    session="2026-01-05",
                    expires=T + 4 * DAY + 80,
                    due=T + 4 * DAY + 1000,
                ),
            )


def test_receipt_id_conflict_reopen_dividend_and_preserve_cash():
    with Ledger() as b:
        buy(b)
        commit(b)
        b.apply("sale", "sell", T + 20, **sale())
        b.apply("paid", "payment", T + 2 * DAY, execution="e", amount=50000)
        s = b.apply(
            "div", "dividend", T + 2 * DAY, lot="a", execution="d", record=T + 7, gross=200, clears="2026-01-03"
        )
        assert s["locked"] == 60000 and s["nav"] == 90200
        for _ in range(2):
            s = b.apply("income", "payment", T + 2 * DAY + 1, execution="d", amount=200)
            assert s["cash"] == 90200 and s["locked"] == 0
        s = b.apply("income", "payment", T + 2 * DAY + 1, execution="d", amount=201)
        assert s["disputes"] and s["cash"] == 90200 and s["nav"] is None


def test_identity_time_version_bounds_and_missing_mark():
    with Ledger() as b:
        buy(b)
        commit(b)
        for change in (
            dict(generation=2),
            dict(venue="BSE"),
            dict(instrument="TCS"),
            dict(observed=T + 10),
            dict(quote=""),
            dict(price=0),
        ):
            with pytest.raises(Denied):
                b.apply("sale", "sell", T + 20, **sale(**change))
        with pytest.raises(Denied):
            b.apply("stale", "mark", T + 21, expected_version=0, lot="a", price=1)
        s = b.apply("missing", "mark", T + 21, lot="a", price=None)
        assert s["nav"] is None and s["held"] == 1 and s["available"] == 0
        with pytest.raises(Denied):
            b.apply("backdate", "mark", T + 20, lot="a", price=59999)
        s = b.apply("late", "sell", T + 22, **sale())
        assert s["held"] == 0 and s["nav"] == 90000


def test_action_crossing_unresolved_order_and_fractional_payment():
    with Ledger() as b:
        buy(b)
        commit(b)
        s = b.apply("reverse", "split", T + 18, lot="a", new=1, old=2, tick=1)
        assert s["lots"]["a"]["blocked"]
        with pytest.raises(Denied):
            b.apply("premature", "recover_split", T + 19, lot="a", action="reverse")
        b.apply("cancel", "release", T + 21, lot="a", intent="i", cumulative=0, definitive=True)
        s = b.apply("rebase", "recover_split", T + 22, lot="a", action="reverse")
        assert s["held"] == 0 and s["locked"] == 60000 and s["nav"] is None
        s = b.apply(
            "terms", "fractional", T + 23, action="rebase", execution="half", gross=59800, fees=0, clears="2026-01-03"
        )
        assert s["locked"] == 60000 and s["outstanding"] == 59800
        s = b.apply("settle", "payment", T + 2 * DAY, execution="half", amount=59800)
        assert s["locked"] == 0 and s["loss"] == 200


def test_supervised_next_session_reduction_keeps_original_breach():
    with Ledger() as b:
        buy(b, horizon="intraday")
        b.apply("due", "trigger", T + 1000, lot="a", reason="timer", price=None, quote="clock")
        b.apply("close", "deadline", T + 1000, lot="a")
        next_day = T + DAY
        execution = sale(executed=next_day + 20, observed=next_day + 15, received=next_day + 16)
        with pytest.raises(Denied):
            b.apply("auto", "simulate", next_day + 20, **execution)
        b.apply("permit", "supervise", next_day, lot="a", approval="fixture-review", expires=next_day + 100)
        s = b.apply("reviewed", "simulate", next_day + 20, **execution)
        assert s["held"] == 0 and s["reports"]["a"]["breach"] and len(s["amendments"]) == 1


def test_generation_and_stop_ratchet():
    with Ledger() as b:
        buy(b)
        b.apply("tighten", "tighten", T + DAY, lot="a", stop=56000, completed=T + 100)
        with pytest.raises(Denied):
            b.apply("widen", "tighten", T + DAY, lot="a", stop=55000, completed=T + 100)
        b.apply("stop", "trigger", T + DAY, lot="a", reason="stop", quote="open", price=55999)
        b.apply("new", "reconnect", T + DAY + 2, lot="a", generation=2)
        evidence = sale(executed=T + DAY + 20, observed=T + DAY + 15, received=T + DAY + 16)
        with pytest.raises(Denied):
            b.apply("old", "simulate", T + DAY + 20, **evidence)
        s = b.apply("rebound", "simulate", T + DAY + 20, **dict(evidence, generation=2, price=61000))
        assert s["held"] == 0 and s["outstanding"] == 61000


def test_timer_replaces_cancelled_target_after_definitive_no_fill():
    with Ledger() as b:
        buy(b)
        commit(b, reason="target", price=62000)
        b.apply("due", "trigger", T + 1000, lot="a", reason="timer", quote="clock", price=None)
        b.apply("cancel", "release", T + 1001, lot="a", intent="i", cumulative=0, definitive=True)
        s = b.apply(
            "new-sale",
            "simulate",
            T + 1100,
            **sale(intent="j", observed=T + 1050, received=T + 1060, executed=T + 1100),
        )
        assert s["held"] == 0 and s["intents"]["j"]["trigger"]["reason"] == "timer"


def test_late_receipt_uses_generation_interval_at_execution_after_restart(tmp_path):
    path = tmp_path / "generations.india33.sqlite"
    with Ledger(path) as b:
        buy(b)
        commit(b)
        b.apply("second", "reconnect", T + 13, lot="a", generation=2)
        b.apply("third", "reconnect", T + 21, lot="a", generation=3)
    with Ledger(path) as b:
        for wrong in (sale(), sale(generation=3), sale(generation=2, observed=T + 12)):
            with pytest.raises(Denied):
                b.apply("wrong", "sell", T + 25, **wrong)
        s = b.apply("late", "sell", T + 25, **sale(generation=2))
        assert s["held"] == 0 and s["outstanding"] == 50000


@pytest.mark.parametrize(
    "reason,price,gross",
    [("stop", 50000, 150000), ("target", None, 50000), ("stop", None, 50001)],
)
def test_delayed_price_cannot_change_confirmed_trade_or_violate_order(reason, price, gross):
    with Ledger() as b:
        buy(b, tick=5)
        commit(b, reason=reason, price=62000 if reason == "target" else 54000)
        b.apply("sale", "sell", T + 20, **sale(price=price, sale_fee=None))
        s = b.apply("price", "price", T + 25, execution="e", gross=gross, fees=0, supersedes=None)
        assert s["disputes"] and s["lots"]["a"]["disputed"]
        assert s["held"] == 0 and s["locked"] == 60000 and s["outstanding"] == 0
        assert s["claims"]["e"]["net"] is None and s["nav"] is None


def test_delayed_unit_price_uses_execution_quantity_and_original_tick():
    with Ledger() as b:
        buy(b)
        b.apply("split", "split", T + 6, lot="a", new=3, old=1, tick=5)
        commit(b, quantity=2)
        b.apply("sale", "sell", T + 20, **sale(quantity=2, price=None, sale_fee=None))
        b.apply("again", "split", T + 21, lot="a", new=2, old=1, tick=1)
        s = b.apply("price", "price", T + 25, execution="e", gross=40002, fees=0, supersedes=None)
        assert s["disputes"] and s["outstanding"] == 0 and s["held"] == 2


@pytest.mark.parametrize("receipt", ["paid", "overpaid"])
def test_disputed_old_receipt_freezes_additions_but_allows_other_protection(receipt):
    with Ledger() as b:
        buy(b)
        commit(b)
        b.apply("sale", "sell", T + 20, **sale())
        t = T + 2 * DAY
        b.apply("paid", "payment", t, execution="e", amount=50000)
        ids = dict(KEYS, issuer="B", instrument="TCS")
        b.apply("new", "reserve", t, **plan(**ids, lot="b", session="2026-01-03", expires=t + 80, due=t + 1000))
        b.apply("next", "buy", t + 5, **ids, lot="b", price=60000, observed=t + 2, received=t + 3, quote="q4")
        s = b.apply(receipt, "payment", t + 6, execution="e", amount=1)
        assert s["lots"]["a"]["disputed"] and s["nav"] is None
        b.apply("stop", "trigger", t + 10, lot="b", price=55000, reason="stop", quote="q5")
        evidence = sale(
            **ids, lot="b", intent="j", execution="f", observed=t + 15, received=t + 16, executed=t + 20, quote="q6"
        )
        s = b.apply("exit", "simulate", t + 20, **evidence)
        assert s["held"] == 0 and s["outstanding"] == 50000
        b.apply("credit", "payment", t + 21, execution="f", amount=50000)
        with pytest.raises(Denied, match="valuation"):
            b.apply("another", "reserve", t + 22, **plan(lot="c", session="2026-01-03", expires=t + 80, due=t + 1000))


def test_replacement_requires_observation_after_release():
    with Ledger() as b:
        buy(b)
        commit(b, reason="target", price=62000)
        b.apply("stop", "trigger", T + 50, lot="a", price=55000, reason="stop", quote="bid")
        b.apply("release", "release", T + 100, lot="a", intent="i", cumulative=0, definitive=True)
        with pytest.raises(Denied, match="chronology"):
            b.apply(
                "stale", "simulate", T + 101, **sale(intent="j", observed=T + 60, received=T + 61, executed=T + 101)
            )
        fresh = sale(intent="j", observed=T + 101, received=T + 102, executed=T + 103)
        assert b.apply("fresh", "simulate", T + 103, **fresh)["held"] == 0


def test_reverse_split_retires_unknown_share_mark_after_fraction_reconciles(tmp_path):
    path = tmp_path / "reverse.india33.sqlite"
    with Ledger(path) as b:
        buy(b)
        b.apply("unknown", "mark", T + 6, lot="a", price=None)
        split = b.apply("reverse", "split", T + 7, lot="a", new=1, old=2, tick=1)
        assert split["held"] == 0 and split["nav"] is None and split["locked"] == 60000
        terms = b.apply(
            "terms", "fractional", T + 8, action="reverse", execution="half", gross=59800, fees=0, clears="2026-01-02"
        )
        assert terms["locked"] == 60000 and terms["outstanding"] == 59800
        b.apply("paid", "payment", T + DAY, execution="half", amount=59800)
    with Ledger(path) as restored:
        state = restored.snapshot()
        assert state["nav"] == state["cash"] == 99800 and state["loss"] == 200
        assert not state["unknown_marks"] and not state["locked"]


def test_partial_reverse_split_still_needs_whole_share_mark():
    with Ledger() as b:
        buy(b)
        b.apply("unknown", "mark", T + 6, lot="a", price=None)
        b.apply("split", "split", T + 7, lot="a", new=3, old=2, tick=1)
        terms = b.apply(
            "terms", "fractional", T + 8, action="split", execution="half", gross=20000, fees=0, clears="2026-01-02"
        )
        assert terms["held"] == 1 and terms["nav"] is None
        assert b.apply("mark", "mark", T + 9, lot="a", price=40000)["nav"] == 100000
