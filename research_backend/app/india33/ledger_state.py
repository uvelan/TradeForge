"""Pure deterministic reducer for already validated synthetic evidence.

The caller proves the quote contract, depth, mapping, trading/clearing calendars,
first eligible observation, event vetoes and forecast. We additionally bind
the held listing, trigger, order, price grid and causal sequence here.
"""

from datetime import date
from fractions import Fraction
from math import ceil

from .ledger_contract import START, amount, check, day


def identity(*keys):
    check(all(isinstance(x, str) and 0 < len(x.strip()) <= 160 for x in keys), "missing identity")


def grid(price, tick):
    check(amount(price, 1) % amount(tick, 1) == 0, "off grid")
    return price


def initial():
    return dict(
        version=0,
        at=0,
        cash=START,
        free=START,
        nav=START,
        capacity=START,
        peak=START,
        drawdown=0,
        loss=0,
        locked=0,
        held=0,
        available=0,
        outstanding=0,
        lots={},
        claims={},
        intents={},
        fractions={},
        disputes=[],
        reports={},
        alerts=[],
        quotes=[],
        overshoot=0,
        amendments=[],
        unknown_marks=[],
    )


def dispute(s, event_id, lot=None):
    if lot is not None:
        s["lots"][lot]["disputed"] = True
    s["disputes"].append(event_id)


def summarize(s, policy):
    claims = list(s["claims"].values())
    s["outstanding"] = sum(c["balance"] for c in claims)
    s["loss"] = sum(max(0, c["basis"] - c["net"]) for c in claims if c["net"] is not None)
    active = {c["lot"] for c in claims if c["balance"] or c["net"] is None}
    active.update(f["lot"] for f in s["fractions"].values() if not f.get("resolved"))
    occupied = held = available = encumbered = mark = 0
    for key, lot in s["lots"].items():
        held += lot["held"]
        available += lot["held"] - lot["committed"]
        check(0 <= lot["committed"] <= lot["held"], "inventory invariant")
        lot["active"] = bool(lot["pending"] or lot["held"] or key in active or lot["blocked"] or lot.get("disputed"))
        if lot["active"]:
            occupied += lot["lock"]
            if lot["pending"]:
                encumbered += lot["lock"]
            elif lot["held"]:
                encumbered += max(0, lot["exit_fee"] - lot["charged"])
                mark += lot["held"] * lot["mark"]
    encumbered += sum(max(0, -c["balance"]) for c in claims)
    uncertain = (
        s["unknown_marks"]
        or s["disputes"]
        or any(c["net"] is None for c in claims)
        or any(not f.get("resolved") for f in s["fractions"].values())
        or any(lot["blocked"] for lot in s["lots"].values())
    )
    nav = None if uncertain else s["cash"] + s["outstanding"] + mark
    if nav is not None:
        s["peak"] = max(s["peak"], nav)
        s["drawdown"] = max(s["drawdown"], s["peak"] - nav)
    capacity = min(
        START - max(s["loss"], s["drawdown"]),
        policy.aggregate_cap,
        policy.issuer_cap,
        policy.sector_cap,
        policy.gap_cap,
        policy.loss_cap - s["loss"],
        policy.drawdown_cap - s["drawdown"],
    )
    s.update(
        nav=nav,
        capacity=max(0, capacity),
        free=s["cash"] - encumbered,
        held=held,
        available=available,
        locked=occupied,
        overshoot=max(s["overshoot"], -capacity, -s["cash"]),
    )
    if s["free"] < 0 or capacity <= 0:
        s["alerts"].append("funding review")


class Transition:
    def __init__(self, state, policy, event, at):
        self.s = state
        self.p = policy
        self.event = event
        self.at = at

    def admission(self, cost, session, issuer, replacing=0):
        s = self.s
        check(self.at < self.p.valid_until and s["nav"] is not None, "policy or valuation")
        check(
            s["locked"] == replacing and cost <= min(s["capacity"], s["free"] + replacing), "occupied slot or full cost"
        )
        entries = [lot for lot in s["lots"].values() if lot.get("bought") and lot["session"] == session]
        check(len(entries) < 3 and all(lot["issuer"] != issuer for lot in entries), "daily fill/issuer")
        for c in s["claims"].values():
            if c["kind"] == "sale":
                check(self.at - c["executed"] >= 60000, "cooldown")
                check(not (day(c["executed"]) == session and c["net"] > c["basis"]), "first win")

    def reserve(
        self,
        *,
        lot,
        issuer,
        venue,
        instrument,
        sector,
        limit,
        stop,
        target,
        tick,
        entry_fee,
        exit_fee,
        expires,
        due,
        latency,
        session,
        generation,
        horizon,
    ):
        fields = dict(locals())
        del fields["self"]
        identity(lot, issuer, instrument, sector)
        check(lot not in self.s["lots"] and venue in ("NSE", "BSE"), "listing/lot")
        check(horizon in ("swing", "intraday", "ownership"), "horizon")
        check(
            session == day(self.at) == day(expires) and self.at + amount(latency, 1) < expires < amount(due),
            "expired or invalid session",
        )
        check(horizon != "intraday" or day(due) == session, "intraday deadline")
        amount(generation, 1)
        check(grid(stop, tick) < grid(limit, tick) < grid(target, tick), "barrier order")
        lock = limit + amount(entry_fee) + amount(exit_fee)
        self.admission(lock, session, issuer)
        self.s["lots"][lot] = dict(
            fields,
            lock=lock,
            pending=True,
            blocked=False,
            held=0,
            committed=0,
            basis=0,
            decision=self.at,
            charged=0,
            triggers=[],
            connections=[dict(start=self.at, generation=generation)],
        )

    def cancel(self, *, lot, definitive):
        item = self.s["lots"][lot]
        check(definitive is True and item["pending"], "verified no-fill required")
        item.update(pending=False, cancelled=self.at)

    def observation(self, item, start, observed, received, executed, quote, generation, venue, instrument, issuer):
        identity(quote)
        check(
            (venue, instrument, issuer, amount(generation, 1))
            == tuple(item[k] for k in ("venue", "instrument", "issuer", "generation")),
            "listing/generation",
        )
        check(
            start + item["latency"] <= amount(observed) < amount(received) < amount(executed) <= self.at
            and executed - observed <= 10000
            and day(observed) == day(executed),
            "execution chronology",
        )
        check(quote not in self.s["quotes"], "observation reuse")
        self.s["quotes"].append(quote)

    def buy(self, *, lot, price, observed, received, quote, generation, venue, instrument, issuer):
        item = self.s["lots"][lot]
        check(item["pending"] and self.at < item["expires"], "inactive reservation")
        self.observation(
            item, item["decision"], observed, received, self.at, quote, generation, venue, instrument, issuer
        )
        check(item["stop"] < grid(price, item["tick"]) <= item["limit"], "entry range")
        cost = price + item["entry_fee"]
        lock = cost + item["exit_fee"]
        self.admission(lock, item["session"], issuer, item["lock"])
        self.s["cash"] -= cost
        item.update(
            pending=False,
            bought=self.at,
            raw_price=price,
            original_qty=1,
            original_basis=cost,
            basis=cost,
            mark=price,
            held=1,
            lock=lock,
        )

    def trigger(self, *, lot, reason, quote, price):
        item = self.s["lots"][lot]
        identity(quote)
        check(item["held"] and reason in ("stop", "mandatory", "target", "timer"), "no trigger")
        if reason == "timer":
            check(self.at >= item["due"], "early timer")
        else:
            if price is not None or reason != "mandatory":
                grid(price, item["tick"])
            if reason == "stop":
                check(price <= item["stop"], "stop inactive")
            elif reason == "target":
                check(price >= item["target"], "target inactive")
        item["triggers"].append(dict(reason=reason, at=self.at, quote=quote, price=price, id=self.event))

    def reconnect(self, *, lot, generation):
        item = self.s["lots"][lot]
        check(item["held"] and amount(generation, 1) > item["generation"], "invalid reconnect")
        item["connections"].append(dict(start=self.at, generation=generation))
        item.update(generation=generation, reconnected=self.at)

    def tighten(self, *, lot, stop, completed):
        item = self.s["lots"][lot]
        check(
            item["held"]
            and item["horizon"] == "swing"
            and item["bought"] <= amount(completed)
            and day(completed) < day(self.at)
            and grid(stop, item["tick"]) >= item["stop"],
            "invalid ratchet",
        )
        item["stop"] = stop

    def supervise(self, *, lot, approval, expires):
        item = self.s["lots"][lot]
        identity(approval)
        check(
            item["held"]
            and lot in self.s["reports"]
            and day(self.at) > item["session"]
            and self.at < amount(expires)
            and day(expires) == day(self.at),
            "supervision window",
        )
        item["supervision"] = dict(id=approval, at=self.at, expires=expires)

    def commit(self, *, lot, intent, quantity):
        item = self.s["lots"][lot]
        identity(intent)
        check(
            intent not in self.s["intents"] and item["triggers"] and not item["blocked"] and not item.get("disputed"),
            "unavailable intent",
        )
        check(amount(quantity, 1) <= item["held"] - item["committed"], "fenced quantity")
        if item["horizon"] == "intraday":
            normal = day(self.at) == item["session"] and lot not in self.s["reports"]
            check(normal or self.at < item.get("supervision", {}).get("expires", 0), "deadline frozen")
        priority = ("stop", "mandatory", "target", "timer")
        candidates = [t for t in item["triggers"] if t["id"] not in item.get("cancelled_targets", ())]
        check(candidates, "fresh trigger required")
        trigger = min(candidates, key=lambda x: priority.index(x["reason"]))
        self.s["intents"][intent] = dict(
            lot=lot,
            reserved=quantity,
            remaining=quantity,
            filled=0,
            at=self.at,
            trigger=trigger,
            state="execution unknown",
            generation=item["generation"],
            authority=item.get("supervision"),
        )
        item["committed"] += quantity

    def release(self, *, lot, intent, cumulative, definitive):
        order = self.s["intents"][intent]
        check(definitive is True, "unknown execution")
        if lot != order["lot"] or amount(cumulative) != order["filled"]:
            dispute(self.s, self.event, order["lot"])
            return
        item = self.s["lots"][lot]
        if order["remaining"]:
            item["released"] = self.at
        if order["remaining"] and order["trigger"]["reason"] == "target":
            item.setdefault("cancelled_targets", []).append(order["trigger"]["id"])
        item["committed"] -= order["remaining"]
        order.update(remaining=0, state="final")

    def deadline(self, *, lot):
        item = self.s["lots"][lot]
        check(item.get("bought") and self.at >= item["due"] and lot not in self.s["reports"], "deadline")
        self.s["reports"][lot] = dict(
            at=self.at,
            due=item["due"],
            held=item["held"],
            committed=item["committed"],
            locked=self.s["locked"],
            cash=self.s["cash"],
            breach=bool(item["held"]),
        )
        if item["held"]:
            self.s["alerts"].append("unsold at close")

    def simulate(self, **evidence):
        """Local simulation only. Persist intent and final fill in one commit."""
        item = self.s["lots"][evidence["lot"]]
        check(
            evidence["executed"] == self.at
            and evidence["price"] is not None
            and evidence["sale_fee"] is not None
            and evidence["execution"] not in self.s["claims"],
            "local simulation requires complete new evidence",
        )
        self.commit(lot=evidence["lot"], intent=evidence["intent"], quantity=evidence["quantity"])
        order = self.s["intents"][evidence["intent"]]
        order["local"] = True
        order["decision"] = max(
            order["trigger"]["at"],
            item.get("reconnected", 0),
            item.get("released", 0),
            item.get("adjusted", 0),
            item.get("supervision", {}).get("at", 0),
        )
        self.sell(**evidence)

    def sell(
        self,
        *,
        lot,
        intent,
        execution,
        quantity,
        price,
        sale_fee,
        executed,
        observed,
        received,
        quote,
        generation,
        venue,
        instrument,
        issuer,
        clears,
    ):
        evidence = dict(locals())
        del evidence["self"]
        identity(execution)
        s = self.s
        if execution in s["claims"]:
            if s["claims"][execution]["evidence"] != evidence:
                dispute(s, self.event, s["claims"][execution]["lot"])
            return
        item = s["lots"][lot]
        order = s["intents"][intent]
        if lot != order["lot"] or amount(quantity, 1) > order["remaining"]:
            dispute(s, self.event, order["lot"])
            return
        if item["horizon"] == "intraday" and (
            day(executed) != item["session"] or (lot in s["reports"] and executed > s["reports"][lot]["at"])
        ):
            check(
                order["authority"] and order["authority"]["at"] <= executed < order["authority"]["expires"], "rollover"
            )
        if item.get("unresolved_ratio"):
            check(executed < item["effective"], "quantity basis uncertain")
        # Delayed confirmations must use the connection active at execution.
        connection = next((c for c in reversed(item["connections"]) if c["start"] <= executed), None)
        check(connection is not None, "execution chronology")
        start = max(order.get("decision", order["at"]), connection["start"])
        self.observation(
            dict(item, generation=connection["generation"]),
            start,
            observed,
            received,
            executed,
            quote,
            generation,
            venue,
            instrument,
            issuer,
        )
        check(quote != order["trigger"]["quote"], "trigger reuse")
        if price is not None:
            grid(price, item["tick"])
            check(order["trigger"]["reason"] != "target" or price >= item["target"], "target limit")
        if sale_fee is not None:
            amount(sale_fee)
        basis = item["basis"] * quantity // item["held"]
        item["basis"] -= basis
        item["held"] -= quantity
        item["committed"] -= quantity
        order["filled"] += quantity
        order["remaining"] -= quantity
        if not order["remaining"]:
            order["state"] = "final"
        if not item["held"] and lot in s["unknown_marks"]:
            s["unknown_marks"].remove(lot)
        self.claim(execution, lot, "sale", executed, clears, basis, evidence)
        # Later splits must not change an earlier execution's pricing constraints.
        s["claims"][execution].update(
            tick=item["tick"], minimum=item["target"] if order["trigger"]["reason"] == "target" else 0
        )
        if lot in s["reports"]:
            s["amendments"].append(dict(report=lot, execution=execution, received=self.at))
        if price is not None and sale_fee is not None:
            self.price(execution=execution, gross=price * quantity, fees=sale_fee, supersedes=None)

    def claim(self, execution, lot, kind, executed, clears, basis, evidence):
        identity(execution, clears)
        check(
            execution not in self.s["claims"]
            and date.fromisoformat(clears).isoformat() == clears
            and clears >= day(executed),
            "claim or clearing date",
        )
        self.s["claims"][execution] = dict(
            lot=lot,
            kind=kind,
            executed=executed,
            clears=clears,
            basis=basis,
            evidence=evidence,
            net=None,
            balance=0,
            paid=0,
            fees=0,
            revision=None,
            receipts=[],
            currency="INR",
            status="valuation pending",
        )

    def price(self, *, execution, gross, fees, supersedes):
        c = self.s["claims"][execution]
        if c["revision"] != supersedes:
            dispute(self.s, self.event, c["lot"])
            return
        item = self.s["lots"][c["lot"]]
        net = amount(gross) - amount(fees)
        if c["kind"] == "sale":
            evidence = c["evidence"]
            price, remainder = divmod(gross, evidence["quantity"])
            if (
                remainder
                or price <= 0
                or price % c["tick"]
                or price < c["minimum"]
                or evidence["price"] not in (None, price)
                or (supersedes is None and evidence["sale_fee"] not in (None, fees))
            ):
                dispute(self.s, self.event, c["lot"])
                return
            item["charged"] += fees - c["fees"]
            if item["charged"] > item["exit_fee"]:
                self.s["alerts"].append("fee reserve exceeded")
        balance = net - c["paid"]
        c.update(
            gross=gross,
            fees=fees,
            net=net,
            balance=balance,
            valued=self.at,
            revision=self.event,
            status="receivable" if balance > 0 else "payable" if balance < 0 else "reconciled",
        )

    def payment(self, *, execution, amount):
        c = self.s["claims"][execution]
        check(day(self.at) >= c["clears"] and c["net"] is not None, "unconfirmed clearing")
        check(type(amount) is int and amount, "invalid payment")
        if c["balance"] * amount < 0 or abs(amount) > abs(c["balance"]):
            dispute(self.s, self.event, c["lot"])
            return
        c["paid"] += amount
        c["balance"] -= amount
        self.s["cash"] += amount
        c["receipts"].append(dict(id=self.event, amount=amount, at=self.at))
        if c["balance"] == 0:
            c["status"] = "reconciled"

    def split(self, *, lot, new, old, tick):
        item = self.s["lots"][lot]
        check(item["held"] and not item["blocked"], "no convertible shares")
        ratio = Fraction(amount(new, 1), amount(old, 1))
        amount(tick, 1)
        if item["committed"]:
            item.update(
                blocked=True, unresolved_ratio=[new, old], effective=self.at, action=self.event, adjusted_tick=tick
            )
            self.s["alerts"].append("reconcile original quantity basis")
            return
        units = item["held"] * ratio
        whole = int(units)
        fraction = units - whole
        if fraction:
            remaining = int(item["basis"] * whole / units)
            self.s["fractions"][self.event] = dict(
                lot=lot, units=[fraction.numerator, fraction.denominator], basis=item["basis"] - remaining, at=self.at
            )
            item["basis"] = remaining
        for name in ("stop", "target", "limit", "mark"):
            ticks = item[name] / ratio / tick
            item[name] = (ceil(ticks) if name in ("stop", "target") else int(ticks)) * tick
        item.update(held=whole, tick=tick, adjusted=self.at)
        # Fractional claims retain their own valuation and settlement fences.
        if not whole and lot in self.s["unknown_marks"]:
            self.s["unknown_marks"].remove(lot)
        if whole and (not 0 < item["stop"] < item["target"] or not item["mark"] or not item["limit"]):
            item["blocked"] = True
            self.s["alerts"].append("reconcile adjusted barriers")

    def recover_split(self, *, lot, action):
        item = self.s["lots"][lot]
        check(not item["committed"] and item["action"] == action, "unresolved order")
        new, old = item.pop("unresolved_ratio")
        item["blocked"] = False
        if item["held"]:
            self.split(lot=lot, new=new, old=old, tick=item["adjusted_tick"])

    def fractional(self, *, action, execution, gross, fees, clears):
        f = self.s["fractions"][action]
        check(not f.get("resolved"), "fraction already reconciled")
        self.claim(execution, f["lot"], "fraction", self.at, clears, f["basis"], dict(action=action))
        f["resolved"] = execution
        self.price(execution=execution, gross=gross, fees=fees, supersedes=None)

    def dividend(self, *, lot, execution, record, gross, clears):
        item = self.s["lots"][lot]
        check(
            item["bought"] <= amount(record) <= self.at
            and (
                item["held"]
                or any(
                    c["lot"] == lot and c["kind"] == "sale" and c["executed"] > record
                    for c in self.s["claims"].values()
                )
            ),
            "ownership interval",
        )
        self.claim(execution, lot, "income", self.at, clears, 0, dict(record=record))
        self.price(execution=execution, gross=gross, fees=0, supersedes=None)

    def mark(self, *, lot, price):
        item = self.s["lots"][lot]
        check(item["held"], "not held")
        unknown = self.s["unknown_marks"]
        if price is None:
            if lot not in unknown:
                unknown.append(lot)
        else:
            item["mark"] = grid(price, item["tick"])
            if lot in unknown:
                unknown.remove(lot)
