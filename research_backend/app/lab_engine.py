"""Offline Forex experiments use the same risk, candle, execution and fee contracts as paper trading."""

from copy import deepcopy
from datetime import UTC, datetime
from itertools import combinations
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from . import automation_template, strategy_routes
from .lab_metrics import select
from .portfolio_engine import Engine, initialize
from .portfolio_risk import MINUTE, Contract, Limits, Order, Session
from .portfolio_store import read
from .portfolio_tape import VERSION, bind, quotes
from .strategy_evidence import fingerprint

POLICY = "FOREX_LAB_V1:" + VERSION
LONDON = ZoneInfo("Europe/London")
NY = ZoneInfo("America/New_York")
Key = Annotated[str, Field(pattern=r"^PF-[0-9a-f]{32}$")]
Version = Annotated[str, Field(pattern=r"^SV-[0-9a-f]{32}$")]


class Recipe(Contract):
    name: str = Field(min_length=1, max_length=90)
    versions: list[Version] = Field(min_length=1, max_length=4)
    risk_bps: list[Annotated[int, Field(ge=1, le=200)]] = Field(min_length=1, max_length=5)
    targets: list[Annotated[int, Field(ge=1, le=20)]] = Field(default_factory=list, max_length=4)
    combinations: Literal["TOGETHER", "SINGLES", "SUBSETS"] = "TOGETHER"
    minimum: int = Field(ge=1, le=500, default=3)
    seed: int = Field(ge=0, le=2**31 - 1, default=42)
    iterations: int = Field(ge=100, le=10000, default=1000)
    extra_slippage: int = Field(ge=0, le=100, default=0)
    extra_fee: int = Field(ge=0, le=10000, default=0)
    hours: Literal["ALL", "LONDON", "NEW_YORK"] = "ALL"

    @model_validator(mode="after")
    def unique(self):
        if (
            len(set(self.targets)) != len(self.targets)
            or len(set(self.versions)) != len(self.versions)
            or len(set(self.risk_bps)) != len(self.risk_bps)
        ):
            raise ValueError("Duplicate strategies or risk levels")
        return self


class Study(Recipe):
    sessions: list[Key] = Field(min_length=1, max_length=24)
    train: int = Field(default=0, ge=0, le=23)

    @model_validator(mode="after")
    def ordered(self):
        if len(set(self.sessions)) != len(self.sessions) or self.train >= len(self.sessions):
            raise ValueError("Use distinct windows and leave a test window")
        return self


def library():
    examples = []
    for symbol in ("EURUSD", "GBPUSD"):
        for direction in ("LONG", "SHORT"):
            for frame in ("M1", "M5"):
                d = automation_template.starter()
                d["name"] = f"{symbol} {frame} · Gap retest · {direction.lower()}"
                d["description"] = (
                    "Fixed direction study after partial close mitigation of either gap direction."
                )
                d["instruments"]["primary"].update(source="DUKASCOPY_SAVED", symbol=symbol)
                d["timeframes"].update(trigger=frame, context=frame)
                d["indicators"][0]["timeframe"] = frame
                d["trade_intent"]["direction"] = direction
                examples.append(d)
    for direction in ("bullish", "bearish"):
        d = strategy_routes.template_v2(direction)
        basic = automation_template.starter()
        for key in ("risk", "management", "execution"):
            d[key] = basic[key]
        d["risk"]["instrument_limits"].append({"role": "COMPARISON", "max_risk_percent": 0.5})
        d.update(
            name=f"EURUSD / GBPUSD · {direction} CRT and SMT",
            status="READY_FOR_EVALUATION",
            description="M5 CRT reclaim then exact-bar M1 divergence and bound expansion. Simulated BID clocks.",
            expiry={"unit": "SECONDS", "count": 9000},
        )
        d["trade_intent"].update(entry={"kind": "MARKET"}, expiry=basic["expiry"])
        d["timeframes"]["trigger"] = "M1"
        d["indicators"][1].update(timeframe="M1", settings={"period": 2, "alignment_bars": 0})

        def phase(name, expected):
            cond = strategy_routes.rule(name + "_rule", "crt", "CRT_STATE", expected)
            cond.update(selection="BOUND_FAMILY", same_family_as="crt_reference")
            return {"type": "GROUP", "id": name, "operator": "ALL", "children": [cond]}

        d["trigger"] = phase("trigger", "EXPANSION_OBSERVED")
        d["invalidation"] = phase("invalidation", "OPPOSITE_BOUNDARY_REACHED")
        examples.append(d)
    return examples


def candidates(request, limits):
    n = len(request.versions)
    sizes = {"TOGETHER": [n], "SUBSETS": range(1, n + 1), "SINGLES": [1]}[request.combinations]
    options = []
    for size in sizes:
        for ids in combinations(request.versions, size):
            for risk in sorted(request.risk_bps):
                if risk > limits["trade_bps"]:
                    raise ValueError("Risk grid exceeds the first account's per-trade limit")
                for target in sorted(request.targets) or [None]:
                    options.append(
                        {
                            "key": f"C{len(options) + 1:02d}",
                            "versions": list(ids),
                            "risk_bps": risk,
                            "target_r": target,
                        }
                    )
    if len(options) > 24 or len(options) * len(request.sessions) > 192:
        raise ValueError("Reduce to 24 candidates and 192 candidate-window pairs")
    return options


def freeze(conn, request):
    spec = request.model_dump()
    spec.update(policy=POLICY, windows=[])
    previous = -1
    for key in request.sessions:
        row, state, manifest, config, _ = read(conn, key)
        if row["status"] not in ("COMPLETE", "HALTED") or manifest["policy"] != VERSION:
            raise ValueError("Use finished paper sessions with the current replay policy")
        if config["start_ms"] <= previous:
            raise ValueError("Order windows chronologically with no shared time, including liquidation")
        previous = state["last_ms"]
        if not spec["windows"]:
            limits = deepcopy(config["limits"])
            limits["fee_cents_per_lot"] += request.extra_fee
            limits["slippage_points"] += request.extra_slippage
            spec["limits"] = Limits.model_validate(limits).model_dump()
            spec["candidates"] = candidates(request, limits)
        elif config["limits"] != spec["windows"][0]["original_limits"]:
            raise ValueError("Use identical account settings across windows")
        # Pin each revision, even if later edits or archival change the catalog.
        cfg = Session.model_validate({**config, "versions": request.versions})
        bindings = bind(conn, cfg)
        for v in bindings:
            for target in request.targets:
                variant(v, target)
        spec["windows"].append(
            {
                "session": key,
                "root": row["root"],
                "tape": state["tape"],
                "start_ms": cfg.start_ms,
                "end_ms": cfg.end_ms,
                "symbols": cfg.symbols,
                "original_limits": config["limits"],
                "bindings": bindings,
            }
        )
    return spec


def variant(version, target):
    # Targets affect exit management only. Preserve the signal graph and attribution.
    if target is None:
        return version
    if target < version["definition"]["risk"]["min_reward_risk"]:
        raise ValueError("Target grid violates a strategy minimum")
    order = version["order"]
    candidate = Order.model_validate({**order, "target_points": order["stop_points"] * target})
    return {**version, "order": candidate.model_dump()}


def tasks(spec, completed):
    """Earlier folds become development data only after their blind evaluation."""
    n = len(spec["windows"])
    for i in range(n):
        order = [c["key"] for c in spec["candidates"]]
        if spec["train"] and i >= spec["train"]:
            winner = select(spec, completed, i)
            if winner:
                order.remove(winner)
                order.insert(0, winner)
            if i == n - 1:
                order = [winner] if winner else []
        for key in order:
            if (i, key) not in completed:
                return i, key
    return None


def session_at(ms):
    instant = datetime.fromtimestamp(ms / 1000, UTC)
    return (
        "LONDON"
        if 7 <= instant.astimezone(LONDON).hour < 12
        else "NEW_YORK"
        if 8 <= instant.astimezone(NY).hour < 13
        else "OTHER"
    )


class Trial(Engine):
    """Collect excursion and lifecycle evidence without writing any account events."""

    def __init__(self, key, state, versions, hours):
        super().__init__(key, state, versions)
        self.hours = hours
        self.live = {}
        self.trades = []
        self.decisions = []
        self.actions = []

    def submit(self, order, caps, origin):
        if self.hours != "ALL" and self.hours != session_at(self.s["cursor"]):
            self.event("FILTERED", reason="OUTSIDE_LOCAL_HOURS", symbol=order["symbol"], origin=origin)
            return
        super().submit(order, caps, origin)

    def event(self, kind, **data):
        super().event(kind, **data)
        item = self.events.pop()
        if kind == "DECISION":
            item.pop("trace")
            self.decisions.append(item)
            return
        self.actions.append(item)
        if kind == "ENTRY":
            direction = 1 if item["side"] == "BUY" else -1
            quote = item["quote"]
            adverse = (item["price"] - (quote["bid"] if direction == 1 else quote["ask"])) * direction
            self.live[item["order_id"]] = {
                "id": item["order_id"],
                "opened": item["ms"],
                "symbol": item["symbol"],
                "side": item["side"],
                "strategy": item["origin"]["version"],
                "entry": item["price"],
                "risk": item["risk"],
                "session": session_at(item["ms"]),
                "stop_points": abs(item["stop"] - item["price"]),
                "target_points": abs(item["target"] - item["price"]),
                "spread": quote["ask"] - quote["bid"],
                "quantity": item["quantity"],
                "gross": 0,
                "mae": adverse,
                "mfe": 0,
            }
        if kind in ("CLOSE", "REDUCE"):
            trade = self.live[item["order_id"]]
            trade["gross"] += item["gross"]
            if kind == "CLOSE":
                trade.update(closed=item["ms"], net=item["net"], reason=item["reason"], exit=item["price"])
                self.trades.append(self.live.pop(item["order_id"]))

    def manage(self, p, q):
        trade = self.live[p["order_id"]]
        move = ((q["bid"] if p["sign"] == 1 else q["ask"]) - p["entry"]) * p["sign"]
        trade["mae"] = max(trade["mae"], -move)
        trade["mfe"] = max(trade["mfe"], move)
        super().manage(p, q)


def run_trial(conn, spec, index, key, check):
    w = spec["windows"][index]
    row, saved, manifest, raw, _ = read(conn, w["session"])
    if w["root"] != row["root"] or saved["tape"] != w["tape"] or spec["policy"] != POLICY:
        raise ValueError("Study evidence changed")
    c = next(c for c in spec["candidates"] if c["key"] == key)
    limits = {**spec["limits"], "trade_bps": c["risk_bps"]}
    cfg = Session.model_validate({**raw, "versions": c["versions"], "limits": limits})
    versions = [variant(v, c["target_r"]) for v in w["bindings"] if v["version_id"] in c["versions"]]
    state = initialize(cfg, manifest, versions)
    engine = Trial(f"{w['session']}-{key}", state, versions, spec["hours"])
    while state["status"] not in ("HALTED", "COMPLETE"):
        check()
        right = min(state["cursor"] + MINUTE, state["last_ms"])
        engine.advance(quotes(conn, w["session"], manifest, state["cursor"], right), right)
    net = state["cash"] - limits["capital_cents"]
    if engine.live or sum(t["net"] for t in engine.trades) != net or state["positions"] or state["orders"]:
        raise ValueError("Study trades do not reconcile")
    return {
        "net": net,
        "drawdown": state["max_drawdown"],
        "halt": state["halt"],
        "fees": state["fees"],
        "trades": engine.trades,
        "actions": engine.actions,
        "decisions": engine.decisions,
        "rejected": sum(e["kind"] == "REJECT" for e in engine.actions),
        "state_hash": fingerprint(state),
    }
