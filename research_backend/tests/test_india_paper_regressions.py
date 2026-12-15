"""Offline regressions for historical and forward paper comparability."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from research_backend.app import db
from research_backend.app.markets import calendar, forward, history, portfolio as pf
from research_backend.app.markets import providers, store, validation
from research_backend.app.markets.contracts import IST, Session, canonical

OPEN = int(datetime(2026, 2, 2, 9, 15, tzinfo=IST).timestamp() * 1000)
DAY = 86_400_000
SYMBOLS = [f"EQ{i}" for i in range(6)]


class PaperComparability(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DATABASE", Path(directory) / "paper.db"))
        self.enterContext(patch.object(providers, "now", lambda: self.clock))
        self.clock = OPEN
        with db.transaction() as conn:
            conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
            store.install(conn)
        self.rules = pf.Rules(capital=100000, risk=50, daily_loss=1000, stop=50,
                              reward=2, slots=6, slip=0, window=5, volume_pct=100)
        self.ids = []
        self.break_minute = None
        self.signal_minute = 5
        self.minutes = 10

    def timestamp(self, day, second):
        pause = self.break_minute
        extra = 120 if pause is not None and second >= 60 * pause else 0
        return OPEN + day * DAY + 1000 * (second + extra)

    def schedule(self, day):
        start = self.timestamp(day, 0)
        end = self.timestamp(day, self.minutes * 60)
        date = datetime.fromtimestamp(start / 1000, IST).date().isoformat()
        breaks = []
        if self.break_minute is not None:
            minute = 15 + self.break_minute
            breaks = [[f"09:{minute:02d}", f"09:{minute+2:02d}"]]
        calendar.save(calendar.Override(
            venue="NSE", day=date, closed=False, start="09:15",
            end=datetime.fromtimestamp(end / 1000, IST).strftime("%H:%M"),
            reference="fixture calendar", breaks=breaks))
        return date, start, end

    def price(self, minute, final):
        if minute < self.signal_minute:
            return 10000
        return 10100 if minute < self.signal_minute + 2 else final

    def baseline(self):
        validation.save(validation.Save(name="Paper sample", expected=0,
                                        venue="NSE", rules=self.rules))
        for day in range(6):
            date, _, end = self.schedule(day)
            for symbol in SYMBOLS:
                spec = Session(venue="NSE", symbol=symbol, day=date)
                bars = []
                for minute in range(self.minutes):
                    px = self.price(minute, 10170)
                    bars.append([self.timestamp(day, minute * 60), px, px, px, px, 10])
                self.ids.append(history.publish(spec, "KITE", "TRADE", "fixture", bars, end)["id"])
        report = pf.backtest(pf.Run(ids=self.ids, rules=self.rules, holdout="2026-02-03"))
        self.assertEqual(report["periods"]["holdout"]["summary"]["trades"], 30)

    def record(self, day, *, loss=False, unrelated=False):
        _, start, end = self.schedule(day)
        session = f"{day:032x}"
        self.clock = start - 1000
        with db.transaction() as conn:
            conn.execute("UPDATE market_capture SET state='COMPLETE'")
            conn.execute("""INSERT INTO market_capture
                (id,venue,provider,symbols,started,deadline,heartbeat,state)
                VALUES(?,?,?,?,?,?,?,'RUNNING')""",
                (session, "NSE", "KITE", canonical(SYMBOLS), self.clock, end, self.clock))
        rules = self.rules.model_copy(update={"capital": 200000 + day}) if unrelated else self.rules
        key = forward.create(forward.Start(session=session, rules=rules))["id"]
        if unrelated:
            self.clock = end
            forward.step(key)
            return
        seq = 0
        seconds = list(range(0, self.minutes * 60, 60))
        seconds.append((self.signal_minute + 1) * 60 + 1)
        for second in sorted(seconds):
            px = self.price(second // 60, 9500 if loss else 10300)
            self.clock = self.timestamp(day, second)
            with db.transaction() as conn:
                for symbol in SYMBOLS:
                    seq += 1
                    conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                                 (session, seq, symbol, self.clock, self.clock, px, px, px,
                                  second + 1, "OBSERVED"))
                conn.execute("UPDATE market_capture SET observations=?,heartbeat=? WHERE id=?",
                             (seq, self.clock, session))
            forward.step(key)
            if second == (self.signal_minute + 1) * 60:
                state = json.loads(db.one("SELECT state FROM desk_forward WHERE id=?", (key,))["state"])
                self.last_trace = state["lanes"][SYMBOLS[0]].get("trace")

    def sample(self):
        self.baseline()
        for day in range(6, 11):
            self.record(day)

    def test_control_uninterrupted(self):
        self.sample()
        self.assertEqual(validation.drift("NSE")[0]["eligibility"], "PAPER_ELIGIBLE")
        self.record(11, loss=True)
        self.assertEqual(validation.drift("NSE")[0]["eligibility"], "DEMOTED")

    def test_unrelated_accounts_cannot_hide_loss(self):
        self.baseline()
        for day in range(6, 12):
            self.record(day, loss=(day == 6))
        before = validation.drift("NSE")[0]
        self.assertEqual((before["eligibility"], before["trades"]), ("DEMOTED", 36))
        for day in range(12, 107):
            self.record(day, unrelated=True)
        after = validation.drift("NSE")[0]
        self.assertEqual((after["eligibility"], after.get("trades")), ("DEMOTED", 36))

    def test_unrelated_reports_cannot_hide_baseline(self):
        self.sample()
        before = validation.drift("NSE")[0]
        self.assertEqual(before["eligibility"], "PAPER_ELIGIBLE")
        for i in range(100):
            rules = self.rules.model_copy(update={"capital": 200000 + i})
            pf.backtest(pf.Run(ids=self.ids[:6], rules=rules))
        after = validation.drift("NSE")[0]
        self.assertEqual((after["eligibility"], after.get("baseline")),
                         ("PAPER_ELIGIBLE", before["baseline"]))

    def test_break_after_trades_preserves_coverage(self):
        self.break_minute = 8
        self.sample()
        rows = validation.drift("NSE")
        self.assertEqual(sum(row["forward"]["trades"] for row in rows if "forward" in row), 30)
        self.assertEqual(rows[0]["eligibility"], "PAPER_ELIGIBLE", rows[0]["status"])

    def test_break_before_signal_preserves_opening_range(self):
        self.break_minute = 6
        self.signal_minute = 11
        self.minutes = 16
        self.baseline()
        self.record(6)
        self.assertEqual(validation.drift("NSE")[0]["forward"]["trades"], 6, self.last_trace)


if __name__ == "__main__":
    unittest.main()
