"""Offline regressions for historical and forward paper comparability."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from research_backend.app import db
from research_backend.app.markets import acquisition, cohorts, diagnostics, imports, review, sources, tape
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

    def record(self, day, *, loss=False, unrelated=False, skipped=None):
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
            if second == skipped:
                continue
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

    def test_missing_minute_before_break_never_qualifies(self):
        self.break_minute = 8
        self.baseline()
        self.record(6, skipped=420)
        self.assertFalse(validation.drift("NSE")[0]["comparable"])

    def test_replay_audit_includes_fills_and_missing_depth(self):
        self.record(6)
        key = db.one("SELECT id FROM desk_forward")["id"]
        receipt = diagnostics.audit(key)
        self.assertEqual(len(receipt["comparisons"]), 12)
        self.assertTrue(all(x["exceeds_displayed"] is None for x in receipt["comparisons"]))
        self.assertFalse(receipt["routing"])
        self.assertEqual(diagnostics.audit(key)["id"], receipt["id"])

    def test_dated_cohort_splits_membership_and_isin(self):
        def listing(start, end, isin):
            return dict(venue="NSE", symbol="TEST", isin=isin, start=start, end=end,
                        source="https://www.nseindia.com/")
        rows = [listing("2025-01-01", "2025-02-01", "INE000000001"),
                listing("2025-02-01", None, "INE000000002")]
        register = acquisition.register(acquisition.Register(listings=rows))
        members = tape.report("MEMBERSHIP", dict(intervals={"TEST": [["2025-01-03", "2025-02-03", "fixture"]]}))
        req = cohorts.Cohort(venue="NSE", registry_id=register["id"], membership_id=members["id"],
                             start="2025-01-01", end="2025-03-01")
        pages = cohorts.plan(req)
        self.assertEqual([(x["start"], x["end"], x["isin"]) for _, x in pages],
            [("2025-01-03", "2025-01-29", "INE000000001"),
             ("2025-01-30", "2025-01-31", "INE000000001"),
             ("2025-02-01", "2025-02-02", "INE000000002")])
        self.assertEqual(acquisition.cohort(req)["counts"], [{"status": "QUEUED", "n": 3}])
        self.assertEqual(acquisition.cohort(req)["counts"], [{"status": "QUEUED", "n": 3}])
        partial = acquisition.register(acquisition.Register(listings=rows[:1]))
        with self.assertRaises(HTTPException):
            acquisition.cohort(req.model_copy(update={"registry_id": partial["id"]}))

    def test_calendar_manual_precedence_and_atomic_failure(self):
        first = calendar.Override(day="2027-01-04", venue="BSE", closed=False, reference="https://www.bseindia.com/")
        calendar.save(first.model_copy(update={"closed": True}))
        end = first.model_copy(update={"day": "2027-01-06"})
        with self.assertRaises(HTTPException):
            sources.import_calendar(sources.CalendarBatch(days=[first, end]))
        self.assertIsNone(calendar.schedule("BSE", datetime(2027, 1, 6).date()))
        sources.import_calendar(sources.CalendarBatch(days=[first, first.model_copy(update={"day": "2027-01-05"})]))
        self.assertTrue(calendar.schedule("BSE", datetime(2027, 1, 4).date()).closed)
        self.assertFalse(calendar.schedule("BSE", datetime(2027, 1, 5).date()).closed)

    def test_archived_notices_keep_source_and_publication(self):
        from scripts.public_catalog import NSE_RSS
        payload = dict(schemaVersion=1, source=dict(feedUrl=NSE_RSS), items=[
            dict(symbol="TEST", subject="Example filing", publishedAt="2025-02-03T10:00:00+05:30",
                 url="https://www.nseindia.com/filing")])
        with patch.object(providers, "read", AsyncMock(side_effect=[b"bad xml", json.dumps(payload).encode()])):
            report = asyncio.run(imports.exchange_announcements())
        self.assertTrue(report["archival"])
        self.assertEqual(report["added"], 1)
        self.assertIn("nse-rss", report["unavailable"])

    def test_model_cannot_change_capital_or_dispatch(self):
        candidate = dict(supported=True, signal="VWAP", side="BUY", window=15, volume_pct=150, structure=[])
        request = validation.DraftRequest(rules=self.rules, description="VWAP long with volume")
        with patch.object(review, "complete", AsyncMock(return_value=dict(model="fixture", candidate=candidate))):
            result = asyncio.run(validation.draft(request))
            self.assertEqual(result["rules"]["capital"], self.rules.capital)
            self.assertFalse(result["routing"])
            candidate["capital"] = 500000
            with self.assertRaises(HTTPException):
                asyncio.run(validation.draft(request))

    def test_missing_entitlements_are_explicit(self):
        with patch.object(providers, "env", return_value=""), patch.object(providers, "_token", None):
            result = asyncio.run(diagnostics.feeds(sources.Stock(venue="BSE", symbol="TEST", isin="INE000000001")))
        self.assertFalse(result["routing"])
        self.assertEqual([p["code"] for p in result["providers"]], [503, 503])
