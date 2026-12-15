"""Paper fills from committed MT5 tick windows. No terminal access or broker routing."""

from decimal import Decimal
from typing import Literal

from pydantic import Field

from .automation_source import POLICY as SIGNAL_POLICY
from .portfolio_engine import Engine, initialize
from .portfolio_risk import Command, Contract, Limits, Session, mark
from .portfolio_tape import signals

POLICY = "FORWARD_USD_V1:" + SIGNAL_POLICY
GAP = 30_000
TERMINAL = ("COMPLETE", "HALTED", "UNPRICED", "INTERRUPTED")


class Request(Contract):
    command_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,80}$")
    recording: str = Field(pattern=r"^[a-f0-9]{32}$")
    mode: Literal["FORWARD", "BACKTEST"]
    name: str = Field(min_length=1, max_length=80)
    limits: Limits
    versions: list[str] = Field(default_factory=list, max_length=4)
    benchmark: str | None = Field(None, pattern=r"^FW-[a-f0-9]{32}$")


def points(value):
    scaled = Decimal(str(value)) * 100000
    if not scaled.is_finite() or not 1 <= scaled <= 100000000 or scaled != int(scaled):
        raise ValueError("Expected a positive five-decimal USD quote")
    return int(scaled)


def quote(t):
    if t["market_utc_ms"] > t["received_utc_ms"]:
        raise ValueError("Future tick rejected")
    return {
        "symbol": t["symbol"],
        "ms": t["market_utc_ms"],
        "received": t["received_utc_ms"],
        "ordinal": t["ordinal"],
        "sequence": t["sequence"],
        "bid": points(t["bid"]),
        "ask": points(t["ask"]),
    }


def initial(spec):
    cfg = Session.model_validate(spec["config"])
    state = initialize(
        cfg,
        {
            "anchors": spec["anchors"],
            "opening": {},
            "terminal": {"limit": spec["until"] + 1},
        },
        spec["versions"],
    )
    state.update(
        status="RUNNING",
        attempt=spec["attempt"],
        through=spec["through"],
        cursor=cfg.start_ms - 1,
        ignored_late=0,
        processed=0,
        wins=0,
        closed_net=0,
        curve=[0],
        operator=0,
        manual=False,
        drift=False,
        last_commit=spec["commit"],
        liquidation_after=0,
    )
    return state


def freshness(state, now):
    return all(0 <= now - item["ms"] <= GAP for item in state["quotes"].values())


def performance(state):
    n = state["closed"]
    return {
        "closed": n,
        "wins": state["wins"],
        "net": state["closed_net"],
        "expectancy": round(state["closed_net"] / n, 2) if n else None,
        "win_rate": round(state["wins"] / n, 5) if n else None,
        "drawdown": state["max_drawdown"],
        "equity": mark(state)["equity"],
    }


def comparison(state, ref):
    if not ref:
        return None
    m = performance(state)
    enough = min(m["closed"], ref["metrics"]["closed"]) >= 30
    delta = (
        None
        if not m["closed"]
        else round(m["expectancy"] - ref["metrics"]["expectancy"], 2)
    )
    return {
        **ref,
        "delta": delta,
        "status": "MANAGED"
        if state["manual"]
        else "SMALL_SAMPLE"
        if not enough
        else "BELOW_BASELINE"
        if delta < 0
        else "AT_OR_ABOVE",
    }


class Desk(Engine):
    def __init__(self, key, state, spec):
        super().__init__(key, state, spec["versions"])
        self.spec = spec
        self.observed = 0
        self.on_executable = None

    def event(self, kind, **values):
        if kind == "CLOSE":
            self.s["closed_net"] += values["net"]
            self.s["wins"] += int(values["net"] > 0)
            self.s["curve"] = (self.s["curve"] + [self.s["closed_net"]])[-101:]
        super().event(kind, **values)

    def minute_signals(self, stamp):
        if self.s["status"] != "RUNNING" or self.observed >= self.s["end_ms"]:
            return ()
        return signals(
            self.s,
            self.versions,
            stamp,
            recording={
                "recording_id": self.spec["request"]["recording"],
                "feed_id": self.spec["feed"],
                "policy": POLICY,
            },
        )

    def submit(self, order, caps, origin):
        # A candle can close earlier than the instant at which its data became known.
        # No trade may fill on that same batch, even when it contains subsequent ticks.
        before = self.s["cursor"]
        self.s["cursor"] = max(self.observed, before)
        try:
            super().submit(order, caps, origin)
        finally:
            self.s["cursor"] = before

    def match(self, q):
        # A slow evaluation may finish after later windows have been committed.
        # Do not consume a quote that predates publication of an automated order.
        pending = self.s["orders"][q["symbol"]]
        if q["ms"] > pending.get("published", 0):
            super().match(q)

    def clock(self, stamp):
        super().clock(stamp)
        if not self.s["halt"] and not freshness(self.s, stamp):
            self.halt("QUOTE_GAP")

    def manage(self, p, q):
        if self.s["halt"] and q["ms"] <= self.s["liquidation_after"]:
            return
        if self.on_executable is not None:
            self.on_executable(p["order_id"], q["sequence"])
        deferred = p["exit"] if q["ms"] <= p.get("exit_after", 0) else None
        if deferred:
            p["exit"] = None
        super().manage(p, q)
        if deferred and p["quantity"]:
            p["exit"] = min(p["quantity"], deferred)

    def stop(self, reason, stamp):
        self.s["liquidation_after"] = stamp
        self.halt(reason)

    def operator(self, cmd, stamp):
        s = self.s
        self.observed = stamp
        s["operator"] += 1
        s["manual"] = True
        if cmd.action == "HALT":
            self.stop("OPERATOR", stamp)
        elif cmd.action == "PAUSE":
            for symbol in sorted(s["orders"]):
                self.cancel(symbol, "PAUSED")
            self.control(cmd)
        else:
            self.control(cmd)
            if cmd.action == "TIGHTEN":
                for p in s["positions"].values():
                    if p["order_id"] == cmd.order_id:
                        p["protection"]["after"] = stamp
            if cmd.action == "EXIT":
                for p in s["positions"].values():
                    if p["order_id"] == cmd.order_id:
                        p["exit_after"] = stamp

    def consume(self, window, ticks, observed):
        s = self.s
        if (
            window["attempt"] != s["attempt"] + 1
            or window["cursor_ms"] != s["cursor"] + 1
        ):
            raise ValueError("Non-contiguous recorder window")
        if window["committed_ms"] < s["last_commit"] or len(ticks) != window["added"]:
            raise ValueError("Recorder time or count mismatch")
        s["last_commit"] = window["committed_ms"]
        s["attempt"] = window["attempt"]
        self.observed = max(observed, s["last_commit"])
        if window["status"] not in ("READ", "RECOVERED"):
            self.stop("FEED_ERROR", self.observed)
            return
        end = window["until_ms"]
        if not s["cursor"] < end <= self.spec["until"] or end > s["last_commit"]:
            raise ValueError("Invalid recorder clock")
        rows = []
        prev = s["cursor"]
        for t in ticks:
            s["through"] += 1
            if (
                t["sequence"] != s["through"]
                or t["attempt"] != s["attempt"]
                or t["symbol"] not in s["quotes"]
            ):
                raise ValueError("Invalid tick sequence")
            if t["late"]:
                if t["market_utc_ms"] >= window["cursor_ms"]:
                    raise ValueError("Invalid late tick")
                s["ignored_late"] += 1
                continue
            q = quote(t)
            if (
                not prev <= q["ms"] < end
                or q["ms"] < window["cursor_ms"]
                or q["received"] > s["last_commit"]
            ):
                raise ValueError("Recorder timestamp mismatch")
            prev = q["ms"]
            if self.observed - q["ms"] > GAP:
                self.stop("STALE_FEED", self.observed)
                continue
            rows.append(q)
        s["processed"] += len(rows)
        if s["status"] != "HALTED":
            self.advance(rows, end - 1)
        ref = comparison(s, self.spec["benchmark"])
        below = bool(ref and ref["status"] == "BELOW_BASELINE")
        if below and not s["drift"]:
            self.event("DRIFT", reason="Expectancy below backtest", delta=ref["delta"])
        s["drift"] = below

    def finish(self, reason):
        for symbol in sorted(self.s["orders"]):
            self.cancel(symbol, reason)
        self.s["status"] = (
            "UNPRICED"
            if self.s["positions"]
            else "COMPLETE"
            if reason == "COMPLETE"
            else "INTERRUPTED"
        )
        self.event(self.s["status"], reason=reason, cash=self.s["cash"])


def fence_submissions(state, events, stamp):
    for event in events:
        if event["kind"] == "SUBMIT":
            pending = state["orders"].get(event["symbol"])
            if pending and pending["order_id"] == event["order_id"]:
                pending["published"] = stamp
                event["published"] = stamp


def transition(key, spec, state, action, windows, on_executable=None):
    desk = Desk(key, state, spec)
    desk.on_executable = on_executable
    if action["kind"] == "CONTROL":
        desk.operator(Command.model_validate(action["command"]), action["stamp"])
    elif action["kind"] == "STOP":
        desk.stop(action["reason"], action["stamp"])
    elif action["kind"] == "END":
        desk.finish(action["reason"])
    else:
        for window, ticks in windows:
            desk.consume(window, ticks, action["stamp"])
            if state["status"] == "HALTED":
                break
    if "published" in action:
        fence_submissions(state, desk.events, action["published"])
    if (
        state["cash"]
        != state["limits"]["capital_cents"] + state["realized"] - state["fees"]
    ):
        raise ValueError("Cash reconciliation failed")
    if (
        state["closed_net"] + sum(p["net"] for p in state["positions"].values())
        != state["cash"] - state["limits"]["capital_cents"]
    ):
        raise ValueError("Trade reconciliation failed")
    return desk.events
