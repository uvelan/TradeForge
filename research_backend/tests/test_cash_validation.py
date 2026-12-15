"""Focused offline checks. Real provider and order credentials are never needed."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from research_backend.app import db
from research_backend.app.markets import (
    broker, calendar, capture, forward, history, imports, intelligence, learning,
    portfolio as pf, providers, safety, sources, store, structure, validation,
)
from research_backend.app.markets.contracts import Session, canonical


def settings(**options):
    defaults=dict(capital=100000,risk=50,daily_loss=150,stop=50,reward=2,
                  slots=3,slip=5,window=10,volume_pct=100)
    return pf.Rules(**(defaults|options))


class CashValidation(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        database=patch.object(db,"DATABASE",Path(temp.name)/"desk.sqlite")
        database.start()
        self.addCleanup(database.stop)
        with db.transaction() as conn:
            conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
            store.install(conn)

    def test_cash_versions(self):
        body=validation.Save(venue="NSE",name="Test rule",expected=0,rules=settings())
        first=validation.save(body)
        with self.assertRaises(HTTPException):
            validation.save(body)
        second=validation.save(body.model_copy(update={"expected":1}))
        self.assertEqual(second["parent"],first["id"])
        self.assertEqual(validation.library("NSE",2**53-1)[0]["revision"],2)

    def test_depth_partial_and_deferred_exit(self):
        rules=settings(depth=True)
        book=pf.new(rules)
        pf.enter(book,rules,"NSE","TEST",1,10000,1,capacity=5)
        self.assertEqual(book["positions"]["TEST"]["quantity"],5)
        pf.manage(book,rules,"NSE","TEST",[2,9000,9000,9000,9000,0],capacity=2)
        self.assertIsNone(pf.metrics(book)["net"])
        pf.manage(book,rules,"NSE","TEST",[3,9800,9800,9800,9800,0],capacity=3)
        self.assertEqual([f["quantity"] for f in book["fills"]],[5,2,3])
        self.assertEqual(pf.metrics(book)["net"],sum(f["net"] for f in book["fills"]))

    def test_halt_survives_reopen(self):
        session=capture.claim(capture.Capture(venue="NSE",symbols=["TEST"],minutes=30))
        state=dict(lanes={"TEST":{"pending":{"side":1}}},book=pf.new(settings()))
        with db.transaction() as conn:
            conn.execute("INSERT INTO desk_forward VALUES(?,?,?,?,?,?,?,?)",
                         ("a",session,canonical(settings().model_dump()),canonical(state),0,1,"RUNNING",1))
        self.assertEqual(safety.emergency()["accounts"],1)
        row=db.one("SELECT * FROM desk_forward")
        self.assertEqual(row["status"],"EXITING")
        self.assertNotIn("pending",json.loads(row["state"])["lanes"]["TEST"])
        with self.assertRaises(HTTPException):
            safety.reset()
        with self.assertRaises(HTTPException):
            forward.create(forward.Start(session=session,rules=settings()))

    def test_exact_smt_and_candle_cutoff(self):
        bar=[[i*60000,100,105,99,100,50] for i in range(9)]
        bar[8][3]=95
        other=[list(b) for b in bar]
        other[8][3]=99
        gate=structure.Structure(pattern="SMT",minutes=3,lookback=2,comparison="PEER")
        self.assertTrue(structure.matches(gate,1,bar,9,{"PEER":other},"TEST"))
        self.assertFalse(structure.matches(gate,1,bar,8,{"PEER":other},"TEST"))
        other[5][0]+=60000
        self.assertFalse(structure.matches(gate,1,bar,9,{"PEER":other},"TEST"))

    def test_holdout_and_resampling(self):
        ids=[]
        for day in ["01","02","03","04","05"]:
            spec=Session(venue="NSE",symbol="TEST",day="2021-02-"+day)
            start,end=[int(d.timestamp()*1000) for d in spec.bounds]
            bars=[[t,10000,10005,9995,10000,100] for t in range(start,end,60000)]
            bars[35][2]=bars[35][4]=10050
            bars[36][1:5]=[10050,10200,10050,10200]
            ids.append(history.publish(spec,"TEST","TRADE","test",bars,end)["id"])
        run=validation.Validation(ids=ids,rules=settings(),train=3,test=1,paths=100)
        result=validation.walk(run)
        self.assertEqual(result["tested_days"],2)
        self.assertEqual(result["id"],validation.walk(run)["id"])
        self.assertTrue(all(max(f["train"])<min(f["test"]) for f in result["folds"]))
        self.assertEqual(validation.bootstrap([-30,-40],100,100,30,"s")["breaches"],100)

    def test_cross_provider(self):
        spec=Session(venue="BSE",symbol="TEST",day="2021-02-02")
        start,end=[int(d.timestamp()*1000) for d in spec.bounds]
        ids=[history.publish(spec,name,"TRADE",name,[[start,100,105,95,close,100]],end)["id"]
             for name,close in [("A",100),("B",102)]]
        diff=sources.compare(sources.Compare(left=ids[0],right=ids[1]))
        self.assertEqual(diff["mismatches"],1)
        self.assertEqual(diff["missing_either"],374)

    def test_calendar_overrides(self):
        day="2025-01-04"
        spec=Session(venue="BSE",symbol="TEST",day=day)
        with self.assertRaises(HTTPException):
            _=spec.bounds
        calendar.save(calendar.Override(venue="BSE",day=day,closed=False,start="10:00",end="11:00",reference="test"))
        self.assertEqual(spec.bounds[0].hour,10)

    def test_image_and_statement_checks(self):
        bars=[123,100,101,95,96,400]
        claim=dict(venue="NSE",symbol="TEST",open_ms=123,open=1,high=1.01,low=.95,close=1,volume=400)
        evidence=dict(venue="NSE",symbol="TEST",scale=100,basis="TRADE")
        self.assertEqual(learning.verify_claim(claim,evidence,bars)["differences"],["close"])
        years=imports.statements({"full_statement":[{"particular":"EPS - Basic",
            "history":[{"period":"Mar 2024","value":10},{"period":"Mar 2025","value":9}]}]})
        self.assertEqual(imports.trends(years)[1]["eps_change"],-1)

    def test_incomplete_provider_snapshot(self):
        req=sources.Stock(venue="NSE",symbol="TEST",isin="INE002A01018")
        with patch.object(sources,"fetch",return_value={}):
            with self.assertRaises(HTTPException):
                asyncio.run(sources.market_quotes([req]))

    def test_financial_receipt(self):
        fact=intelligence.Fact(venue="NSE",symbol="TEST",kind="FINANCIAL",title="test",
            source="https://example.org",published="2021-01-01T10:00:00+05:30",
            values=dict(fcf=1,market_cap=10,ev=12,ebitda=3,debt=5,cash=2,roic1=10,roic2=12,roic3=14))
        with patch.object(providers,"now",return_value=1700000000000):
            intelligence.ingest(intelligence.Batch(items=[fact]))
        self.assertFalse(intelligence.facts("NSE",1699999999999))
        self.assertTrue(intelligence.facts("NSE",1699999999999,clock="PUBLISHED"))
        self.assertEqual(intelligence.enrich([dict(symbol="TEST")],"NSE",1700000000000)[0]["roic"],12)

    def test_annual_joins_and_unavailable_ratios(self):
        from research_backend.app.markets import financials
        req=Session(venue="NSE",symbol="TEST",day="2021-02-02")
        records={}
        for kind,values in [("key-metrics",dict(marketCap=1000,enterpriseValue=1200,returnOnInvestedCapital=.15)),
                            ("balance-sheet-statement",dict(totalDebt=300,cashAndCashEquivalents=100,shortTermDebt=200)),
                            ("income-statement",dict(operatingIncome=150,interestExpense=50,ebitda=200,revenue=1000)),
                            ("cash-flow-statement",dict(freeCashFlow=80))]:
            records[kind]=[dict(symbol="TEST.NS",date=f"{year}-03-31",period="FY",reportedCurrency="INR",**values)
                           for year in (2022,2023,2024)]
        years=financials.annual(records,"TEST.NS")
        f=financials.fact(req,years,"Test","2025-01-01T00:00:00Z")
        metrics=intelligence.fundamentals(f.values)
        self.assertEqual([metrics[k] for k in ("roic","interest_cover","fcf_yield","ev_ebitda","net_debt")],
                         [15,3,8,6,1])
        records["income-statement"].pop()
        with self.assertRaises(HTTPException):
            financials.annual(records,"TEST.NS")

    def test_daily_schedule_offline_idempotency(self):
        from datetime import datetime
        from research_backend.app.markets import automation
        from research_backend.app.markets.contracts import IST
        now=datetime(2025,2,3,8,45,tzinfo=IST)
        spec=automation.Schedule(venue="NSE",enabled=True)
        automation.configure(spec)
        self.assertEqual(automation.due(spec,now),["PREMARKET"])
        with patch.object(sources,"fetch",side_effect=AssertionError("unexpected network call")):
            result=asyncio.run(automation.collect(spec,"2025-02-03","PREMARKET"))
        self.assertFalse(result["failures"])
        self.assertFalse(result["routing"])
        self.assertEqual(automation.due(spec,now),[])
        self.assertEqual(automation.due(spec,now.replace(hour=18)),["REVIEW"])

    def test_tariff_boundaries(self):
        row=dict(venue="NSE",start="2021-02-01",end="2021-02-05",reference="https://example.org",
                 brokerage=3000,cap=2000,exchange=307,sebi=10,stamp=300,stt=2500,gst=18)
        at=int(Session(venue="NSE",symbol="TEST",day="2021-02-05").bounds[0].timestamp()*1000)
        t=pf.tariff(settings(tariffs=[row]),"NSE",at)
        self.assertEqual(pf.fees("NSE",False,1_000_000,t),pf.fees("NSE",False,1_000_000))
        for rules in [settings(tariffs=[row,row]),settings(tariffs=[dict(row,end="2021-02-04")])]:
            with self.assertRaises(HTTPException):
                pf.tariff(rules,"NSE",at)

    def test_late_quote_is_not_admitted_to_completed_minute(self):
        spec=Session(venue="NSE",symbol="TEST",day="2021-02-04")
        start=int(spec.bounds[0].timestamp()*1000)
        end=start+180000
        with db.transaction() as conn:
            conn.execute("""INSERT INTO market_capture
                (id,venue,provider,symbols,started,deadline,heartbeat,state,ended)
                VALUES(?,?,?,?,?,?,?,'COMPLETE',?)""",("0"*32,"NSE","TEST",'["TEST"]',start,end,end,end))
            for seq,ms,receipt in [(1,500,600),(2,119999,120001),(3,120020,120040)]:
                conn.execute("INSERT INTO market_quote VALUES(?,?,?,?,?,?,?,?,?,?)",
                    ("0"*32,seq,"TEST",start+ms,start+receipt,1000,1005,1003,20,"OBSERVED"))
        saved=history.from_recording(history.RecordedDay(session="0"*32,**spec.model_dump()))
        self.assertEqual(len(saved["bars"]),1)
        self.assertEqual(saved["source"]["closing"][0]["seq"],1)

    def test_desk_rejects_ambiguous_protection(self):
        book=dict(positions=[dict(exchange="NSE",symbol="TEST",product="MIS",quantity=7)],
                  active=[dict(id="1",exchange="NSE",symbol="TEST",product="MIS",
                    side="SELL",quantity=5,filled=0,trigger=1000,type="SL",status="TRIGGER PENDING")],
                  unsupported=False,blocked=False,gross=0)
        result=safety.inspect(book)
        self.assertTrue(result["warnings"])
        self.assertFalse(result["routing"])
        self.assertEqual(result["exits"][0]["pending_stop_units"],5)
