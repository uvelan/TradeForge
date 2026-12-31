"""Isolated quote-to-receipt replay. No order transport or current quotes."""

from dataclasses import dataclass
from datetime import date

from .ledger import Ledger
from .ledger_contract import day
from .market import Listing, Quote, entry_batch, example, natural, reduction, require
from .signals import Opening, intraday_entry


@dataclass(frozen=True)
class Instruction:
    listing: Listing
    session: str
    opening: Opening
    horizon: str
    due: int
    close: int
    target: int
    entry_fee: int
    exit_fee: int
    generation: int
    variant: str = "bracket"
    bar_end: int | None = None
    buffer: int = 60000

    def fields(self):
        r = self.listing
        return dict(venue=r.venue, instrument=r.key, issuer=r.issuer, generation=self.generation)


@dataclass(frozen=True)
class Observation:
    at: int
    quote: Quote
    batch: tuple = ()
    veto: bool = False
    continuous: bool = True


@dataclass(frozen=True)
class Calendar:
    """Explicit open intervals and clearing dates for a frozen fixture."""

    sessions: tuple
    clearing: tuple
    revision: str

    def contains(self, stamp):
        return any(start <= stamp < end and day(start) == day(stamp) for start, end in self.sessions)

    def settlement(self, at):
        require(self.revision and self.contains(at), "unknown calendar")
        due = dict(self.clearing)
        require(len(due) == len(self.clearing) and day(at) in due, "missing clearing rule")
        result = due[day(at)]
        require(date.fromisoformat(result) >= date.fromisoformat(day(at)), "impossible settlement")
        return result


def replay(plan, observations, calendar, universe, *, confirmed_payment=None):
    """Replay one preapproved hypothetical lot. Gaps never imply a purchase or sale.

    The caller supplies the entire recorded observation set through close. A
    settlement date is only a due date. No sale proceeds are automatically freed.
    """
    p = plan
    op = p.opening
    listing = p.listing
    require(p.horizon in {"intraday", "swing"} and p.variant in {"time", "stop", "bracket"}, "strategy")
    require(listing in universe and day(op.decision) == p.session and calendar.contains(op.decision), "identity")
    require(
        calendar.contains(p.due)
        and p.close in {end for _, end in calendar.sessions}
        and op.decision < op.expiry < p.due < p.close,
        "timer",
    )
    require(p.horizon != "intraday" or day(p.close - 1) == p.session, "session cutoff")
    require(all(natural(v) for v in (p.entry_fee, p.exit_fee)), "missing fee")
    if p.horizon == "intraday":
        require(
            natural(p.bar_end)
            and 0 <= op.decision - p.bar_end < 45000
            and natural(p.buffer, 1)
            and p.due + p.buffer < p.close,
            "entry window",
        )
    events = tuple(observations)
    require(all(a.at < b.at for a, b in zip(events, events[1:], strict=False)), "ambiguous event order")
    outcome = "no eligible ask"
    notes = []
    trigger = None
    with Ledger() as book:
        book.apply(
            "plan",
            "reserve",
            op.decision,
            **p.fields(),
            lot="one",
            sector=listing.sector,
            limit=op.limit,
            stop=op.stop,
            target=p.target,
            tick=listing.tick,
            entry_fee=p.entry_fee,
            exit_fee=p.exit_fee,
            expires=op.expiry,
            due=p.due,
            latency=op.latency,
            session=p.session,
            horizon=p.horizon,
        )

        def clock():
            nonlocal trigger
            if trigger and trigger[0] != "target":
                return
            if trigger:
                book.apply("target-expiry", "commit", p.due, lot="one", intent="expiry", quantity=1)
                book.apply("expired", "release", p.due, lot="one", intent="expiry", cumulative=0, definitive=True)
            book.apply("trigger-timer", "trigger", p.due, lot="one", reason="timer", price=None, quote="clock")
            trigger = ("timer", p.due)

        bought_at = None
        for event in events:
            t, q = event.at, event.quote
            # A late gap report can invalidate an apparent no-fill through expiry.
            if bought_at is None and (event.continuous is not True or type(event.veto) is not bool):
                outcome = "unknown entry path"
                break
            if t >= p.close:
                break
            if bought_at is None:
                if t >= op.expiry:
                    break
                if event.veto:
                    outcome = "event veto"
                    break
                if t <= op.decision or not calendar.contains(t):
                    continue
                try:
                    batch = entry_batch(event.batch or (q,), universe, t, p.generation, session=op.session)
                    require(batch[listing.key] == q, "selected listing")
                    if q.ask.at < op.decision + op.latency:
                        continue
                    if p.horizon == "intraday":
                        intraday_entry(
                            q,
                            listing,
                            t,
                            p.generation,
                            bar_end=p.bar_end,
                            decision=op.decision,
                            close=p.close,
                            buffer=p.buffer,
                            session=op.session,
                        )
                    price = op.enter(q, listing, t, p.generation)
                except ValueError as exc:
                    outcome = "entry declined: " + str(exc)
                    break
                book.apply(
                    "purchase",
                    "buy",
                    t,
                    **p.fields(),
                    lot="one",
                    price=price,
                    observed=q.ask.at,
                    received=q.ask.received,
                    quote=q.ref,
                )
                bought_at = t
                outcome = "held"
                continue
            if p.due < t:
                clock()
            if not calendar.contains(t):
                notes.append("closed observation ignored")
                continue
            try:
                bid = reduction(q, listing, t, p.generation, 1, session=op.session)
                require(q.bid.at - q.error > bought_at, "pre-purchase bid")
            except ValueError:
                bid = None
                notes.append("unavailable protective bid")
            reason = None
            if bid is not None and p.variant != "time" and bid <= op.stop:
                reason = "stop"
            elif event.veto is not False or event.continuous is not True:
                reason = "mandatory"
            elif bid is not None and p.variant == "bracket" and bid >= p.target:
                reason = "target"
            elif t == p.due:
                reason = "timer"
            if trigger is None and reason:
                trigger = (reason, t)
                book.apply(
                    "trigger-" + reason,
                    "trigger",
                    t,
                    lot="one",
                    reason=reason,
                    price=None if reason == "timer" else bid,
                    quote=q.ref if bid else "clock",
                )
                continue
            if trigger is None:
                continue
            # A breached stop stays due. An unfilled target cannot override it or a timer.
            if trigger[0] == "target" and (bid is None or bid < p.target or reason == "mandatory"):
                if reason in {"stop", "mandatory", "timer"}:
                    book.apply("cancel-target", "commit", t, lot="one", intent="unfilled", quantity=1)
                    book.apply("no-fill", "release", t, lot="one", intent="unfilled", cumulative=0, definitive=True)
                    book.apply(
                        "trigger-" + reason,
                        "trigger",
                        t,
                        lot="one",
                        reason=reason,
                        price=None if reason == "timer" else bid,
                        quote=q.ref if bid else "clock",
                    )
                    trigger = (reason, t)
                continue
            if (
                bid is None
                or q.bid.at - q.error < trigger[1] + op.latency
                or q.bid.at + q.error >= q.bid.received - q.error
                or q.bid.received + q.error >= t
            ):
                continue
            book.apply(
                "execution",
                "simulate",
                t,
                **p.fields(),
                lot="one",
                intent="sale",
                execution="sale",
                quantity=1,
                price=bid,
                sale_fee=p.exit_fee,
                executed=t,
                observed=q.bid.at,
                received=q.bid.received,
                quote=q.ref,
                clears=calendar.settlement(t),
            )
            outcome = trigger[0]
            break
        if bought_at is None and outcome != "unknown entry path":
            book.apply("no-purchase", "cancel", op.expiry, lot="one", definitive=True)
        if bought_at is not None:
            if book.snapshot()["held"]:
                clock()
                book.apply("unknown-mark", "mark", p.close, lot="one", price=None)
            book.apply("close", "deadline", p.close, lot="one")
        frozen = book.snapshot()
        if confirmed_payment is not None:
            require("sale" in frozen["claims"], "no sale to settle")
            ref, when, amount = confirmed_payment
            require(day(when) >= calendar.settlement(frozen["claims"]["sale"]["executed"]), "premature credit")
            book.apply(ref, "payment", when, execution="sale", amount=amount)
        return dict(
            summary=book.snapshot(),
            deadline=frozen,
            journal=book.journal(),
            outcome=outcome,
            notes=notes,
            trigger=trigger,
        )


def fixture(variant="bracket", horizon="intraday"):
    t = 1767240000000
    r = Listing("Lotus", "NSE_EQ|LOT", "NSE", 5, "Industry", "LOT")
    plan = Instruction(
        r,
        day(t),
        Opening(t, 10, t + 1000, 59500, 60100, 60000),
        horizon,
        t + 900000,
        t + 21600000,
        61200,
        30,
        40,
        1,
        variant,
        bar_end=t - 1000,
    )
    calendar = Calendar(((t - 900000, plan.close),), ((day(t), "2026-01-02"),), "fixture-1")
    path = [
        Observation(t + x + 3, example(t + x, ask=price, listing=r))
        for x, price in [(20, 60000), (1000, 59500), (1100, 59480), (900000, 59600), (900100, 59650)]
    ]
    return plan, path, calendar, (r,)
