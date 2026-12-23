"""Known-answer paper bridge rehearsal for disposable verification profiles only."""
from datetime import datetime
from pathlib import Path
from tempfile import gettempdir
from unittest.mock import patch

from research_backend.app import db, paper_orders, paper_session
from research_backend.app.markets import acquisition, calendar, instrument_registry, providers
from research_backend.app.markets import stream_plan, stream_store
from research_backend.app.paper_budget import Account, Conversion

DAY = "2026-02-04"
START = int(datetime.fromisoformat(DAY+"T05:00:00Z").timestamp()*1000)
PAIRS = ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD")
ISIN = "INE000A01001"


class Example:
    """No sockets. Artificial bars, spread, book sizes, feed identities and valuation."""

    def __init__(self, symbols, *, short=False, capital=5_000_000, rr=10000, active=None):
        self.now = START
        self.symbols = symbols
        self.short = short
        self.capital, self.rr = capital, rr
        self.active = symbols if active is None else active
        self.books = {}

    def setup(self):
        path = Path(db.DATABASE).resolve()
        if (not path.is_relative_to(Path(gettempdir()).resolve()) or
                path.name not in ("bridge.db", "tradeforge.sqlite3") or stream_plan.current()["enabled"]):
            raise ValueError("Requires a disposable profile without active observation")
        declarations, listings = [], []
        for name in self.symbols:
            common = dict(permitted_use="PAPER", order_types=["MARKET"], publication_delay_ms=0)
            if name in PAIRS:
                declarations.append(dict(common, venue="FX", symbol=name, provider="MT5",
                    provider_symbol=name+".demo", fx_schedule="NEW_YORK_17", settlement="FX_SPOT",
                    lot_size=100000, tick_size=1, quantity_step=1000))
            else:
                token = "12345" if name == "NSE" else "12346"
                calendar.save(calendar.Override(venue=name, day=DAY, closed=False, reference="synthetic"))
                listings.append(dict(venue=name, symbol="TEST", isin=ISIN, start=DAY,
                                     source="https://example.org/notice", provider_id=token))
                declarations.append(dict(common, venue=name, symbol="TEST", isin=ISIN, provider="KITE",
                    provider_symbol=token, lot_size=1, tick_size=5, quantity_step=1, settlement="CASH_T1"))
        listing = acquisition.register(acquisition.Register(listings=listings))["id"] if listings else None
        saved = instrument_registry.register(instrument_registry.Registration(
            day=DAY, instruments=declarations, listings_id=listing))
        plan = stream_plan.change(stream_plan.Change(action="START", consent=True,
            revision=stream_plan.current()["revision"], registry_id=saved["id"]))
        self.ids = {item["symbol"] if item["venue"] == "FX" else item["venue"]:item["identity"]
                    for item in saved["instruments"]}
        self.groups = plan["groups"]
        lanes = []
        for name in self.active:
            fx = name in PAIRS
            lanes.append(paper_orders.Lane(identity=self.ids[name], quantity=1000 if fx else 100,
                stop_ticks=100 if fx else 20, target_ticks=300 if fx else 60, max_spread_ticks=10,
                fee_cents_per_lot=350 if fx else None))
        account = Account(portfolio="example", currency="USD", capital=self.capital,
                          min_rr_bps=self.rr, risk_limit=min(100000,self.capital))
        self.config = paper_orders.Session(account=account, revision=plan["revision"],
                                          registry_id=saved["id"], lanes=lanes)

    def warm(self):
        self.now = START+422001
        for group in self.groups:
            stream = group["stream_id"]
            state = stream_store.claim(stream, "1"*32, max_rows=6)
            self.books[stream] = (state["generation"], 0)
        sign = -1 if self.short else 1
        history = [(START+minute*60000+1000, {name:110000+sign*(minute-4)*20 if name in PAIRS
                    else [10000,10100,10100,10100,10100,10100,10200][minute] for name in self.symbols})
                   for minute in range(7)]
        # The first post-close bid pulls one point back into each FX gap.
        self.prices = history[-1][1].copy()
        for name in self.symbols:
            if name in PAIRS:
                history[-1][1][name] += sign
        self.append(history+[(self.now,self.prices)])

    def append(self, history, **extras):
        for group in self.groups:
            stream = group["stream_id"]
            gen, cursor = self.books[stream]
            members = {m["identity"] for m in group["members"]}
            rows = []
            for stamp, prices in history:
                for name, bid in prices.items():
                    if self.ids[name] not in members:
                        continue
                    sizes = {} if name in PAIRS else dict(buy_qty=500,sell_qty=500)
                    rows.append(dict(identity=self.ids[name], source_id="a"*64, kind="QUOTE", ordinal=0,
                                     observed_ms=stamp, received_ms=stamp, bid=bid, ask=bid+5) | sizes | extras)
            if rows:
                stream_store.append(stream,"1"*32,gen,expected_cursor=cursor,cursor=self.now,rows=rows)
                self.books[stream] = gen, self.now

    def tick(self, prices=None, delay=500, **extras):
        self.now += delay
        self.append([(self.now, self.prices if prices is None else prices)], **extras)

    def step(self, cmd, *, convert=True, flatten=False):
        rate = Conversion(evidence="b"*64, inr_numerator=83, usd_denominator=1,
                          observed_ms=self.now, received_ms=self.now) if convert else None
        return paper_session.step("example", cmd, conversion=rate, flatten=flatten)


def check_bridge():
    from research_backend.app import paper_ledger
    example = Example(["AUDUSD"])
    with patch.object(providers, "now", side_effect=lambda:example.now):
        example.setup()
        paper_session.start(example.config)
        example.warm()
        key = example.ids["AUDUSD"]
        assert example.step("intent")["results"][key]["status"] == "RESERVED"
        example.tick()
        assert example.step("later")["results"][key]["status"] == "OPEN"
        example.tick({"AUDUSD":110346})
        close = example.step("target")
        assert close["results"][key]["episode_net"] == 291
        assert close == example.step("target") == paper_session.latest("example")
        assert paper_ledger.audit("example")["cash"] == example.capital+291
        check_paper_controls(example)
        stream_plan.change(stream_plan.Change(action="STOP", revision=example.config.revision))


def check_paper_controls(example):
    """Exercise the supervised policy in the same disposable observation profile."""
    from research_backend.app import paper_desk as desk, paper_runtime as runtime
    policy = desk.Limits(win_target=1,max_attempts=3,retry_ms=0,min_rr_bps=15000,
                         usd_cents=1_000_000,inr_paise=10_000_000)
    runtime.change(desk.Change(action="ENABLE",revision="0"*64,consent=True,policy=policy,
            plan=example.config.revision,registry_id=example.config.registry_id,
            identities=[example.ids["AUDUSD"]]))
    owners = {k:("1"*32,g) for k,(g,_) in example.books.items()}
    from research_backend.app import paper_activation
    paper_activation.change(paper_activation.Change(action="ENABLE",revision=paper_activation.ZERO))
    example.tick()
    runtime.tick(owners)
    assert runtime.snapshot("TEST")["lanes"][0]["status"] == "RESERVED"
    change = paper_activation.snapshot("WAITING")
    assert change["enabled"] and not change["current"] and change["items"][0]["action"]=="RETAINED"
    paper_activation.change(paper_activation.Change(action="DISABLE",revision=change["revision"]))
    assert not paper_activation.snapshot("WAITING")["enabled"]
    example.tick()
    runtime.tick(owners)
    example.tick({"AUDUSD":110346})
    runtime.tick(owners)
    status = runtime.snapshot("TEST")
    lane = status["lanes"][0]
    assert lane["evaluation"]["winner"] == "FX_GAP_V1"
    assert lane["evaluation"]["calculations"] == 2
    assert lane["wins"] == 1 and lane["net"] == 291 and lane["reason"] == "WIN_TARGET_REACHED"
    runtime.change(desk.Change(action="PAUSE",revision=status["revision"]))
    assert runtime.snapshot("TEST")["state"] == "PAUSED"
    from research_backend.app import paper_charts
    current = paper_charts.charts()
    assert current["lanes"][0]["wins"] == 1
    assert not paper_charts.charts(after=current["cursor"])["events"]
    opened = next(e for e in current["events"] if e["stage"]=="OPEN")
    prior = paper_charts.charts(receipt=opened["receipt"])
    assert prior["lanes"][0]["quantity"] == 1000
    assert prior["lanes"][0]["wins"] == 0
    from research_backend.app import candidate_trials
    assert candidate_trials.advance(desk.FX)==1
    assert candidate_trials.advance(desk.FX)==0
    first = candidate_trials.history()["items"][0]
    assert candidate_trials.replay(first["id"])["matched"]
    assert not candidate_trials.history(first["id"])["items"]
    from research_backend.app import shadow_review
    example.now += 330001
    assert shadow_review.advance() and not shadow_review.advance()
    review = shadow_review.detail(shadow_review.history()["items"][0]["id"])
    assert review["status"]=="SHADOW_WIN" and review["actual"]["net_minor"]==291
    assert review["observations"]==2
    from research_backend.app import agent_rank
    assert agent_rank.advance() and agent_rank.advance() and not agent_rank.advance()
    item, = agent_rank.history()["items"]
    selection = agent_rank.detail(item["id"])
    assert selection["matched"] and selection["verdict"]["reason"]=="ABSTAIN"
    from research_backend.app import walk_review
    assert walk_review.advance() and not walk_review.advance()
    assert not any(e["stage"]=="CLOSED" for e in prior["events"])
