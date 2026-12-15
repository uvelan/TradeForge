"""Deterministic paper clock and matching. No broker adapter or wall clock."""

from copy import deepcopy

from .offline_market_entry import limit_touched, stop_touched
from .portfolio_risk import DAY, MINUTE, STEP, fee, mark, sign, size
from .portfolio_tape import observe, signals
from .strategy_evidence import fingerprint


def initialize(config, manifest, versions):
    money = config.limits.capital_cents
    state = {
        "cursor": config.start_ms,
        "start_ms": config.start_ms,
        "end_ms": config.end_ms,
        "last_ms": max(manifest["terminal"].values()),
        "status": "PAUSED",
        "halt": None,
        "quotes": manifest["anchors"].copy(),
        "limits": config.limits.model_dump(),
        "cash": money,
        "peak": money,
        "day_open": money,
        "day": config.start_ms // DAY,
        "fees": 0,
        "realized": 0,
        "closed": 0,
        "orders": {},
        "positions": {},
        "sequence": 0,
        "max_drawdown": 0,
        "minutes": {s: {} for s in config.symbols},
        "strategies": {k: None for k in config.versions},
        "tape": fingerprint(manifest),
        "last_signals": {},
    }
    if versions:
        for symbol, bar in manifest["opening"].items():
            state["minutes"][symbol][str(config.start_ms // MINUTE)] = deepcopy(bar)
    return state


class Engine:
    def __init__(self, session, state, versions):
        self.session = session
        self.s = state
        self.versions = versions
        self.limits = state["limits"]
        self.events = []

    def event(self, kind, **values):
        self.s["sequence"] += 1
        number = self.s["sequence"]
        item = {"seq": number, "ms": self.s["cursor"], "kind": kind, **values}
        if kind in ("ENTRY", "REDUCE", "CLOSE"):
            item["fill_id"] = f"{self.session}-F{number}"
        self.events.append(item)

    def preview(self, order, caps):
        symbol = order["symbol"]
        if symbol not in self.s["quotes"]:
            raise ValueError("Instrument outside this session")
        if self.s["halt"] or self.s["cursor"] >= self.s["end_ms"]:
            raise ValueError("Entries disabled")
        if symbol in self.s["positions"] or symbol in self.s["orders"]:
            raise ValueError("Instrument already has an order or position")
        q = self.s["quotes"][symbol]
        if order["kind"] != "MARKET":
            test = limit_touched if order["kind"] == "LIMIT" else stop_touched
            if test(sign(order) > 0, q["bid"], q["ask"], order["price"]):
                raise ValueError("Threshold already crossed at submission")
        return size(self.s, order, caps)

    def submit(self, order, caps, origin):
        symbol = order["symbol"]
        key = f"{self.session}-O{self.s['sequence'] + 1}"
        try:
            preview = self.preview(order, caps)
        except ValueError as exc:
            self.event("REJECT", order_id=key, symbol=symbol, reason=str(exc), order=order, origin=origin)
            return
        pending = {
            "order_id": key,
            "symbol": symbol,
            "order": order,
            "caps": caps,
            "origin": origin,
            "submitted": self.s["cursor"],
            "expires": self.s["cursor"] + order["expiry_seconds"] * 1000,
            "preview": preview,
        }
        self.s["orders"][symbol] = pending
        self.event("SUBMIT", **pending)

    def cancel(self, symbol, reason):
        order = self.s["orders"].pop(symbol)
        self.event("CANCEL", symbol=symbol, order_id=order["order_id"], reason=reason)

    def match(self, q):
        symbol = q["symbol"]
        pending = self.s["orders"].get(symbol)
        if not pending or q["ms"] <= pending["submitted"]:
            return
        order = pending["order"]
        direction = sign(order)
        if order["kind"] != "MARKET":
            test = limit_touched if order["kind"] == "LIMIT" else stop_touched
            if not test(direction > 0, q["bid"], q["ask"], order["price"]):
                return
        self.s["orders"].pop(symbol)
        try:
            sizing = size(self.s, order, pending["caps"], filling=True)
        except ValueError as exc:
            self.event("REJECT", symbol=symbol, order_id=pending["order_id"], reason=str(exc), quote=q)
            return
        qty = min(sizing["quantity"], pending["preview"]["quantity"])
        cost = fee(self.limits, qty)
        self.s["cash"] -= cost
        self.s["fees"] += cost
        position = {
            **sizing,
            "order_id": pending["order_id"],
            "quantity": qty,
            "initial": qty,
            "symbol": symbol,
            "order": order,
            "origin": pending["origin"],
            "sign": direction,
            "opened": q["ms"],
            "partial": False,
            "net": -cost,
            "exit": None,
            "best": sizing["entry"],
        }
        position["risk"] = (order["stop_points"] + self.limits["slippage_points"]) * (qty // STEP) + 2 * cost
        position["pip_value_cents"] = qty // STEP * 10
        position.pop("margin")
        self.s["positions"][symbol] = position
        self.event(
            "ENTRY",
            symbol=symbol,
            order_id=pending["order_id"],
            side=order["side"],
            quantity=qty,
            price=position["entry"],
            fee=cost,
            quote=q,
            stop=position["stop"],
            target=position["target"],
            risk=position["risk"],
            origin=position["origin"],
        )

    def reduce(self, p, q, qty, reason):
        price = (q["bid"] if p["sign"] == 1 else q["ask"]) - p["sign"] * self.limits["slippage_points"]
        gross = (price - p["entry"]) * p["sign"] * (qty // STEP)
        cost = fee(self.limits, qty)
        self.s["cash"] += gross - cost
        self.s["realized"] += gross
        self.s["fees"] += cost
        p["net"] += gross - cost
        p["quantity"] -= qty
        p["pip_value_cents"] = p["quantity"] // STEP * 10
        if not p["quantity"]:
            self.s["positions"].pop(p["symbol"])
            self.s["closed"] += 1
        self.event(
            "REDUCE" if p["quantity"] else "CLOSE",
            symbol=p["symbol"],
            order_id=p["order_id"],
            reason=reason,
            side="SELL" if p["sign"] == 1 else "BUY",
            quantity=qty,
            price=price,
            fee=cost,
            gross=gross,
            net=p["net"],
            remaining=p["quantity"],
            quote=q,
            origin=p["origin"],
        )

    def manage(self, p, q):
        o = p["order"]
        d = p["sign"]
        price = q["bid"] if d == 1 else q["ask"]
        pending = p.get("protection")
        if pending and q["ms"] > pending["after"]:
            p.pop("protection")
            # A trailing stop may have improved while the request was in flight.
            p["stop"] = d * max(d * pending["stop"], d * p["stop"])
            p["target"] = pending["target"]
            self.event("PROTECT", order_id=p["order_id"], symbol=p["symbol"], stop=p["stop"],
                       target=p["target"], reason="MANUAL", quote=q)
        gain = (price - p["entry"]) * d
        reason = None
        if (price - p["stop"]) * d <= 0:
            reason = "STOP_LOSS"
        elif (price - p["target"]) * d >= 0:
            reason = "TAKE_PROFIT"
        elif self.s["halt"]:
            reason = self.s["halt"]
        elif q["ms"] >= self.s["end_ms"]:
            reason = "SESSION_END"
        elif o["time_seconds"] and q["ms"] - p["opened"] >= o["time_seconds"] * 1000:
            reason = "TIME_EXIT"
        if reason:
            self.reduce(p, q, p["quantity"], reason)
            return
        if p["exit"]:
            qty = p["exit"]
            p["exit"] = None
            p["partial"] = True
            self.reduce(p, q, qty, "MANUAL")
            if not p["quantity"]:
                return
        if not p["partial"] and o["partial_points"] and gain >= o["partial_points"]:
            qty = p["initial"] // STEP * o["partial_bps"] // 10000 * STEP
            self.reduce(p, q, qty, "PARTIAL_TARGET")
            p["partial"] = True
        if (price - p["best"]) * d > 0:
            p["best"] = price
        stop = p["stop"] * d
        if o["break_even_points"] and gain >= o["break_even_points"]:
            stop = max(stop, p["entry"] * d)
        if o["trailing_points"] and gain > 0:
            stop = max(stop, p["best"] * d - o["trailing_points"])
        if stop > p["stop"] * d:
            p["stop"] = stop * d
            self.event("PROTECT", symbol=p["symbol"], order_id=p["order_id"], stop=p["stop"], quote=q)

    def halt(self, reason):
        if self.s["halt"]:
            return
        self.s["halt"] = reason
        self.event("HALT", reason=reason)
        for symbol in sorted(self.s["orders"]):
            self.cancel(symbol, reason)
        self.s["status"] = "LIQUIDATING" if self.s["positions"] else "HALTED"

    def guard(self):
        book = mark(self.s)
        equity = book["equity"]
        self.s["peak"] = max(self.s["peak"], equity)
        self.s["max_drawdown"] = max(self.s["max_drawdown"], book["drawdown"])
        if equity <= 0 or book["free"] < 0:
            self.halt("MARGIN")
        elif book["daily_loss"] * 10000 >= self.s["day_open"] * self.limits["daily_bps"]:
            self.halt("DAILY_LOSS")
        elif book["drawdown"] * 10000 >= self.s["peak"] * self.limits["drawdown_bps"]:
            self.halt("DRAWDOWN")
        if self.s["halt"] and not self.s["positions"]:
            self.s["status"] = "HALTED"

    def clock(self, stamp):
        for symbol, p in sorted(self.s["orders"].items(), key=lambda item: (item[1]["expires"], item[0])):
            expiry = min(self.s["end_ms"], p["expires"] + 1)
            if stamp >= expiry:
                self.s["cursor"] = expiry
                self.cancel(symbol, "SESSION_END" if expiry == self.s["end_ms"] else "EXPIRED")
        self.s["cursor"] = stamp
        if stamp // DAY != self.s["day"]:
            self.s["day"] = stamp // DAY
            self.s["day_open"] = mark(self.s)["equity"]
            self.event("UTC_DAY", equity=self.s["day_open"])

    def minute_signals(self, stamp):
        return signals(self.s, self.versions, stamp)

    def minute(self, stamp):
        self.clock(stamp)
        if self.s["halt"] or stamp >= self.s["end_ms"]:
            return
        for version, trace, digest in self.minute_signals(stamp):
            key = version["version_id"]
            self.s["last_signals"][key] = {"ms": stamp, "state": trace["state"], "reason": trace["reason"]}
            self.event(
                "DECISION",
                version=key,
                decision=digest,
                state=trace["state"],
                reason=trace["reason"],
                trace=trace,
            )
            if trace["state"] == "TRIGGER_QUALIFIED":
                intent = trace["entry_intent"]
                if not intent or intent["qualified_at"] * 1000 != stamp:
                    raise ValueError("Invalid strategy confirmation")
                self.submit(
                    version["order"],
                    version["caps"],
                    {"version": key, "decision": digest, "intent": intent["id"]},
                )

    def advance(self, rows, right):
        close = (self.s["cursor"] // MINUTE + 1) * MINUTE
        for q in rows:
            while close <= q["ms"]:
                self.minute(close)
                close += MINUTE
            self.clock(q["ms"])
            symbol = q["symbol"]
            self.s["quotes"][symbol] = q
            observe(self.s, q)
            p = self.s["positions"].get(symbol)
            if p:
                self.manage(p, q)
            self.guard()
            if self.s["status"] == "HALTED":
                return
            if symbol in self.s["orders"]:
                self.match(q)
                self.guard()
                if self.s["status"] == "HALTED":
                    return
        while close <= right:
            self.minute(close)
            close += MINUTE
        self.clock(right)
        if right == self.s["last_ms"]:
            if self.s["positions"] or self.s["orders"]:
                raise ValueError("Terminal quote missing for open exposure")
            self.s["status"] = "COMPLETE"
            self.event("COMPLETE", cash=self.s["cash"])

    def control(self, cmd):
        action = cmd.action
        if action == "HALT":
            self.halt("OPERATOR")
        elif action in ("PAUSE", "RUN", "RETRY"):
            self.s["status"] = (
                "PAUSED" if action == "PAUSE" else ("LIQUIDATING" if self.s["halt"] else "RUNNING")
            )
            self.event(action)
        elif action == "ORDER":
            self.submit(cmd.order.model_dump(), {}, {"manual": cmd.command_id})
        else:
            items = self.s["orders"] if action == "CANCEL" else self.s["positions"]
            found = next((p for p in items.values() if p["order_id"] == cmd.order_id), None)
            if not found:
                raise ValueError("Order or position no longer active")
            if action == "CANCEL":
                self.cancel(found["symbol"], "MANUAL")
            elif action == "TIGHTEN":
                if found["exit"] or found.get("protection") or self.s["halt"]:
                    raise ValueError("A position change is already pending")
                direction = found["sign"]
                quote = self.s["quotes"][found["symbol"]]
                current = quote["bid"] if direction == 1 else quote["ask"]
                stop, target = cmd.protection.stop, cmd.protection.target
                if (stop <= self.limits["slippage_points"]
                        or not (direction * found["stop"] <= direction * stop < direction * current
                                < direction * target <= direction * found["target"])
                        or (stop, target) == (found["stop"], found["target"])):
                    raise ValueError("Tighten at least one level without crossing the executable price or widening either level")
                found["protection"] = {"stop": stop, "target": target, "after": self.s["cursor"]}
                self.event("PROTECT_REQUEST", symbol=found["symbol"], order_id=found["order_id"],
                           stop=stop, target=target)
            elif found["exit"] or (cmd.quantity and cmd.quantity > found["quantity"]):
                raise ValueError("Invalid reduction or exit already requested")
            else:
                found["exit"] = cmd.quantity or found["quantity"]
                self.event(
                    "EXIT_REQUEST", order_id=cmd.order_id, symbol=found["symbol"], quantity=found["exit"]
                )
