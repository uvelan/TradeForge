"""No production account, clock, feed or permission in these rehearsals."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from hashlib import sha256

import pytest

from research_backend.app.paper_authority import ACTIONS, Grant, Guard, Obligation, State
from research_backend.app.paper_lifecycle import (
    DAY,
    TERMS,
    Evidence,
    Registration,
    Rehearsal,
    cancelled_flat,
    inventory,
    outstanding,
    remaining,
)
from research_backend.app.paper_recovery import Store, _digest
from research_backend.app.replay.clock import Access, Quote, Tick
from research_backend.app.replay.opportunities import Parent
from research_backend.app.replay.portfolio import Event, simulate

WINDOW = json.dumps(
    dict(
        id="run",
        start=0,
        end=DAY,
        entry_cutoff=DAY - 300000,
        policy=dict(
            books=["book"], pairs=["X", "Y", "Z"], limits=asdict(TERMS), risk_per_order_cents=109, max_spread_points=10
        ),
    )
).encode()
REG = Registration("run", "book", "feed", sha256(WINDOW).hexdigest(), 0, DAY // 2)
ACCESS = Access("run", 0, DAY - 300000, True, True, "g", 0, DAY, DAY, True, True, 10000)


def guard(s, now, *, generation=None, expiry=DAY):
    gen = generation or s["generation"]
    state = State(
        "book",
        "run",
        REG.policy_sha256,
        "feed",
        gen,
        ("X", "Y", "Z"),
        tuple(Grant(a, gen, 0, expiry) for a in ACTIONS),
        inventory(s),
        trusted=True,
        stopped=s["stopped"],
        health_ms=now,
    )
    return Guard(state, lambda: state, lambda: now, protection_only=False)


def quote(t, bid=1000, depth=1000):
    return Quote("q" + str(t), t, t, Tick(t, 1), bid, bid + 2, depth, depth, True)


def sequence(pair="X", t=60100):
    parent = Parent(pair, pair, t - 100, "BUY", 990, 1010, True, "digest")
    events = tuple(
        Event(pair, Tick(q.observed_ms, 2), q, ACCESS) for q in (quote(t), quote(t + 250), quote(t + 500, 894))
    )
    native = simulate((parent,), events, TERMS)
    return (
        Evidence(
            REG,
            "r" + pair,
            "RESERVE",
            t,
            pair,
            pair,
            1000,
            1003,
            "BUY",
            events[0].quote,
            native.postings[0],
            t - 100,
            0,
        ),
        Evidence(
            REG,
            "f" + pair,
            "FILL",
            t + 250,
            pair,
            pair,
            1000,
            1003,
            "BUY",
            events[1].quote,
            native.postings[1],
            t - 100,
            0,
        ),
        Evidence(REG, "x" + pair, "REDUCE", t + 500, pair, pair, 1000, 893, "BUY", events[2].quote),
        native,
    )


@pytest.fixture(params=["sqlite", "file"])
def book(tmp_path, request):
    b = Rehearsal(Store(tmp_path / "ledger", request.param), REG, WINDOW)
    b.start(guard(dict(generation=1, intents={}, stopped=False), 0))
    return b


def post(b, e, *, now=None, **kwargs):
    now = e.at if now is None else now
    s = b.read()
    return b.post(guard(s, now), s["revision"], e, now=now, **kwargs)


def test_native_parity_and_overrun(book):
    r, f, x, native = sequence()
    assert post(book, r)["committed"] == 109
    with pytest.raises(ValueError, match="risk increase"):
        post(book, replace(f, quote=quote(f.at, 1001), price=1004))
    post(book, f)
    with pytest.raises(ValueError, match="executable"):
        post(book, replace(x, quote=quote(x.at, 894, 999)))
    assert book.read()["intents"]["X"]["due"]
    with pytest.raises(ValueError, match="locked"):
        post(book, sequence("Y", x.at)[0])
    receipt = post(book, x)
    assert receipt["net"] == native.results[0].net_cents == -118
    assert book.read()["intents"]["X"]["overrun"] == 9
    post(book, Evidence(REG, "settle", "SETTLE", 61000, "X", "X"))
    with pytest.raises(ValueError, match="risk limit"):
        post(book, sequence("Y", 120100)[0])


def test_restart_stop_partial_cancel_and_reopen(book):
    r, f, _, _ = sequence()
    post(book, r)
    stop = Evidence(REG, "halt", "STOP", 60200)
    post(book, stop)
    book = Rehearsal(Store(book.store.path, book.store.kind), REG, WINDOW)
    assert post(book, stop)["revision"] == 3
    with pytest.raises(ValueError, match="locked"):
        post(book, f)
    post(book, Evidence(REG, "reject", "REJECT", 60400, "X", "X", 1000))
    partial = Evidence(REG, "late", "LATE", 60350, "X", "X", 500, 1003)
    assert post(book, partial, now=60500) == post(book, partial, now=60501)
    assert post(book, Evidence(REG, "confirmed", "CANCEL", 60600, "X", "X", 500))["committed"] == 109
    post(book, Evidence(REG, "lost", "INTERRUPT", 60700, "X", "X"))
    close = Evidence(REG, "exit", "REDUCE", 60701, "X", "X", 500, 893, quote=quote(60701, 894))
    with pytest.raises(ValueError, match="unpriced"):
        post(book, replace(close, quote=quote(60700, 894)))
    assert post(book, close)["net"] == -63
    assert not cancelled_flat(book.read())
    post(book, Evidence(REG, "paid", "SETTLE", 60702, "X", "X"))
    s = book.read()
    args = dict(boundary=60703, worker_stopped=True, reconciled_digest=_digest(s))
    with pytest.raises(ValueError, match="shutdown"):
        book.verify_shutdown(guard(s, 60703), s["revision"], children_stopped=False, **args)
    final = book.verify_shutdown(guard(s, 60703), s["revision"], children_stopped=True, **args)
    assert cancelled_flat(final)
    with pytest.raises(ValueError, match="conflicting"):
        post(book, replace(partial, price=1004), now=60704)
    assert not cancelled_flat(book.read()) and book.read()["cutoff"] == stop.at


@pytest.mark.parametrize("stage", ["before_commit", "after_commit"])
def test_commit_crash_and_fence(book, stage):
    def crash(point):
        if point == stage:
            raise RuntimeError("crash")

    reserve, fill, _, _ = sequence()
    with pytest.raises(RuntimeError):
        post(book, reserve, fault=crash)
    assert bool(outstanding(book.read())) == (stage == "after_commit")
    assert post(book, reserve)["revision"] == 2
    s = book.read()
    old = guard(s, fill.at)
    new = guard(s, fill.at, generation=2)
    book.handoff(old, new, s["revision"], s["last_id"], _digest(s))
    with pytest.raises(ValueError, match="scope"):
        book.post(old, 3, fill, now=fill.at)
    assert book.post(new, 3, reserve, now=fill.at)["revision"] == 2
    with pytest.raises(ValueError, match="GRANT"):
        book.post(guard(s, fill.at, generation=2, expiry=fill.at), 3, fill, now=fill.at)
    assert book.post(new, 3, fill, now=fill.at)["generation"] == 2


def test_stop_race_and_no_reset(book):
    reserve, fill, _, _ = sequence()
    post(book, reserve)
    s = book.read()
    stop = Evidence(REG, "stop", "STOP", fill.at)

    def attempt(event):
        try:
            return book.post(guard(s, fill.at), 2, event, now=fill.at)
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(x) for x in pool.map(attempt, [stop, fill])) == 1
    post(book, stop)
    assert book.read()["stopped"]
    assert book.read()["attempts"] == ["X"]
    assert remaining(1000, 900, 40, 80) == 40
    assert remaining(1000, 800, 0, 40) == 40
    assert remaining(1000, 1100, 0, 40) == 0
    with pytest.raises(ValueError, match="changed"):
        Rehearsal(book.store, REG, WINDOW + b" ")


def test_attempt_is_spent_and_slots_are_separate(book):
    post(book, sequence()[0])
    assert post(book, sequence("Y")[0])["committed"] == 218
    with pytest.raises(ValueError, match="slot"):
        post(book, sequence("Z")[0])
    post(book, Evidence(REG, "c", "CANCEL", 60200, "X", "X", 1000))
    with pytest.raises(ValueError, match="attempt"):
        post(book, replace(sequence("X", 120100)[0], key="new"))


@pytest.mark.parametrize("intent", ["X", "unknown"])
def test_late_after_flat_is_a_durable_conflict(book, intent):
    post(book, sequence()[0])
    post(book, Evidence(REG, "stop", "STOP", 60110))
    post(book, Evidence(REG, "cancel", "CANCEL", 60120, "X", "X", 1000))
    s = book.read()
    flat = book.verify_shutdown(
        guard(s, 60200),
        s["revision"],
        boundary=60200,
        worker_stopped=True,
        children_stopped=True,
        reconciled_digest=_digest(s),
    )
    assert cancelled_flat(flat)
    new = Evidence(REG, "new", "LATE", 60400, intent, "X", 500, 1003)
    for _ in range(2):
        with pytest.raises(ValueError, match="conflicting"):
            book.post(guard(flat, 60500), 2, new, now=60500)
    assert not cancelled_flat(book.read()) and book.read()["revision"] == flat["revision"] + 1


def test_fractional_partial_never_delays_protection(book):
    post(book, sequence()[0])
    post(book, Evidence(REG, "stop", "STOP", 60110))
    for i, t in enumerate((60400, 60600)):
        post(book, Evidence(REG, "late" + str(i), "LATE", t, "X", "X", 500, 1003))
        post(book, Evidence(REG, "exit" + str(i), "REDUCE", t + 1, "X", "X", 500, 892, quote=quote(t + 1, 893)))
        p = book.read()["intents"]["X"]
        assert not p["open"] and p["unsettled"]
        assert p["net"] == (None if i == 0 else -119)
    assert book.read()["net"] == -119


def test_commit_time_clock_and_owner_recheck(book):
    reserve, fill, _, _ = sequence()
    post(book, reserve)
    s = book.read()
    pin = guard(s, fill.at).binding
    for mutate in ("inventory", "time", "trusted"):
        current = [pin, fill.at]
        owner = Guard(pin, lambda data=current: data[0], lambda data=current: data[1], protection_only=False)

        def advance(stage, field=mutate, data=current):
            if stage == "before_commit":
                if field == "time":
                    data[1] += 30000
                else:
                    data[0] = replace(pin, **{field: () if field == "inventory" else False})

        with pytest.raises(ValueError, match="owner"):
            book.post(owner, 2, fill, now=fill.at, fault=advance)
        assert book.read() == s
    with pytest.raises(ValueError, match="unverified"):
        post(book, replace(fill, registration=replace(REG, run="other")))


def test_elapsed_clock_and_successor_observation(book):
    clock = [0]
    book._timer = lambda: clock[0]
    reserve, fill, _, _ = sequence()
    post(book, reserve)
    clock[0] = 30_000_000_000
    with pytest.raises(ValueError, match="expired"):
        post(book, fill)
    restarted = Rehearsal(book.store, REG, WINDOW, timer=lambda: clock[0])
    with pytest.raises(ValueError, match="expired"):
        post(restarted, fill)
    assert book.read()["revision"] == 2


def test_incomplete_protection_cannot_take_inventory(book):
    reserve, fill, close, _ = sequence()
    post(book, reserve)
    post(book, fill)
    s = book.read()
    pin = guard(s, close.at, generation=2).binding
    successor = replace(pin, grants=tuple(g for g in pin.grants if g.action != "OBSERVE"))
    with pytest.raises(ValueError, match="observation"):
        book.handoff(
            guard(s, close.at),
            Guard(successor, lambda: successor, lambda: close.at),
            s["revision"],
            s["last_id"],
            _digest(s),
        )
    assert book.read() == s
    with pytest.raises(ValueError, match="GRANT"):
        book.post(guard(s, close.at, expiry=close.at), 3, close, now=close.at)
    assert book.read()["intents"]["X"]["due"]
    assert book.read()["alerts"][-1]["reason"] == "REDUCTION_DENIED"


def test_latest_interruption_fences_old_quotes_after_restart(book):
    reserve, fill, close, _ = sequence()
    post(book, reserve)
    post(book, fill)
    for at in (60400, 60700):
        post(book, Evidence(REG, str(at), "INTERRUPT", at, "X", "X"))
    book = Rehearsal(Store(book.store.path, book.store.kind), REG, WINDOW)
    for time in (60600, 60700):
        with pytest.raises(ValueError, match="unpriced"):
            post(book, replace(close, quote=quote(time, 894)), now=60701)
    state = book.read()["intents"]["X"]
    assert state["due"] and state["requested"] == 60400 and state["interrupted"] == 60700
    assert post(book, replace(close, at=60701, quote=quote(60701, 894)))["net"] == -118


def test_settlement_cannot_predate_reduction(book):
    reserve, fill, close, _ = sequence()
    for event in (reserve, fill, close):
        post(book, event)
    prior = book.read()
    for stamp in (60101, close.at - 1):
        with pytest.raises(ValueError, match="uncleared"):
            post(book, Evidence(REG, "paid", "SETTLE", stamp, "X", "X"), now=60700)
        assert book.read() == prior and outstanding(prior) == 109
    assert post(book, Evidence(REG, "paid", "SETTLE", close.at, "X", "X"), now=60700)["committed"] == 0


def test_shutdown_boundary_must_already_have_elapsed(book):
    post(book, Evidence(REG, "stop", "STOP", 60800))
    s = book.read()
    args = dict(worker_stopped=True, children_stopped=True, reconciled_digest=_digest(s))
    for boundary in (60801, DAY):
        with pytest.raises(ValueError):
            book.verify_shutdown(guard(s, 60800), s["revision"], boundary=boundary, **args)
        assert book.read() == s and not cancelled_flat(book.read())
    assert cancelled_flat(book.verify_shutdown(guard(s, 60801), s["revision"], boundary=60800, **args))


@pytest.mark.parametrize("change", [dict(side="SELL"), dict(intent="other"), dict(at=1), dict(at=95000)])
def test_unmatched_late_fill_preserves_hold_and_conflict(book, change):
    post(book, sequence()[0])
    post(book, Evidence(REG, "stop", "STOP", 60110))
    before = book.read()
    event = replace(Evidence(REG, "bad", "LATE", 60400, "X", "X", 500, 1003, side="BUY"), **change)
    for _ in range(2):
        with pytest.raises(ValueError, match="conflicting"):
            post(book, event, now=95001)
    after = Rehearsal(Store(book.store.path, book.store.kind), REG, WINDOW).read()
    assert after["conflict"] and after["intents"] == before["intents"]
    assert after["revision"] == before["revision"] + 1 and outstanding(after) == 109
    assert after["alerts"][-1]["event"]["side"] == event.side


def test_stop_uses_authenticated_clock_even_when_caller_is_ahead(book):
    post(book, sequence()[0])
    s = book.read()
    receipt = book.post(guard(s, 60500), s["revision"], Evidence(REG, "st", "STOP", 60101), now=DAY)
    stopped = book.read()
    assert stopped["stopped"] and stopped["cutoff"] == stopped["last_ms"] == receipt["posted_ms"] == 60500
    assert receipt["reported_ms"] == DAY
    assert post(book, Evidence(REG, "cancel", "CANCEL", 60501, "X", "X", 1000))["committed"] == 0


@pytest.mark.parametrize("mutation", ["stopped", "first_loss", "revoked", "clock", "inventory"])
def test_commit_authorizes_on_one_final_snapshot(book, mutation):
    reserve = sequence()[0]
    s = book.read()
    pin = guard(s, reserve.at).binding
    reads = []

    def latest():
        reads.append(None)
        # The first read establishes scope. Every subsequent snapshot is adverse.
        if len(reads) == 1 or mutation == "clock":
            return pin
        if mutation == "stopped":
            return replace(pin, stopped=True)
        if mutation == "first_loss":
            return replace(pin, first_loss_ms=reserve.at)
        if mutation == "inventory":
            return replace(pin, inventory=(Obligation("X", "alien", 1000, 0),))
        return replace(pin, grants=tuple(replace(g, revoked=True) if g.action == "INCREASE" else g for g in pin.grants))

    owner = Guard(pin, latest, lambda: reserve.at + int(mutation == "clock" and len(reads) > 1), protection_only=False)
    with pytest.raises(ValueError):
        book.post(owner, s["revision"], reserve, now=reserve.at)
    assert len(reads) == 2 and book.read() == s


def test_no_extra_owner_read_can_override_economic_authorization(book):
    reserve = sequence()[0]
    s = book.read()
    pin = guard(s, reserve.at).binding
    reads = []

    def latest():
        reads.append(None)
        return replace(pin, stopped=len(reads) >= 4)

    owner = Guard(pin, latest, lambda: reserve.at, protection_only=False)
    book.post(owner, s["revision"], reserve, now=reserve.at)
    assert len(reads) == 2 and book.read()["revision"] == s["revision"] + 1


def test_late_partial_cannot_reuse_depth_from_before_delivery(book):
    post(book, sequence()[0])
    post(book, Evidence(REG, "stop", "STOP", 60200))
    post(book, Evidence(REG, "a", "LATE", 60400, "X", "X", 500, 1003))
    first = Evidence(REG, "exit", "REDUCE", 60700, "X", "X", 500, 893, quote=quote(60700, 894, 500))
    post(book, first)
    post(book, Evidence(REG, "b", "LATE", 60600, "X", "X", 500, 1003), now=60800)
    reopened = Rehearsal(Store(book.store.path, book.store.kind), REG, WINDOW)
    for stamp in (60700, 60750, 60800):
        with pytest.raises(ValueError, match="unpriced"):
            post(reopened, replace(first, key="again", at=60801, quote=quote(stamp, 894, 500)))
        assert inventory(reopened.read())[0].remaining == 500
    assert post(reopened, replace(first, key="again", at=60801, quote=quote(60801, 894, 500)))["net"] == -118


def test_new_pending_risk_needs_cancellation_permission(book):
    reserve = sequence()[0]
    s = book.read()
    pin = guard(s, reserve.at).binding
    current = replace(pin, grants=tuple(g for g in pin.grants if g.action != "CANCEL"))
    owner = Guard(current, lambda: current, lambda: reserve.at, protection_only=False)
    with pytest.raises(ValueError, match="CANCELLATION_REQUIRED"):
        book.post(owner, s["revision"], reserve, now=reserve.at)
    assert book.read() == s
