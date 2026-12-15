import asyncio
import json

import pytest
from fastapi import HTTPException

from research_backend.app import db
from research_backend.app.markets import broker, intelligence, safety, tickets


def test_no_real_dispatch_even_with_credentials(monkeypatch):
    for key,value in {"DIRECT":"MANUAL","HANDOFF":"REVIEW_ONLY","MAX_INR":"75000","GROSS_INR":"100000",
                      "DAILY_LOSS_INR":"3000","API_KEY":"test","ACCESS_TOKEN":"test","USER_ID":"test"}.items():
        monkeypatch.setenv("TRADEFORGE_KITE_"+key,value)
    assert not broker.enabled()
    for venue in ["NSE","BSE"]:
        assert not tickets.enabled(venue)
    for request in (broker.prepare,broker.send):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(request(None))
        assert exc.value.status_code == 403
    order = dict(id="1",price=10000,quantity=600,filled=0,product="MIS",type="LIMIT")
    book = dict(active=[order],gross=6000000,pnl=0,unsupported=False,blocked=False)
    assert broker.projected_gross(book,5994000,"1") == 5994000
    broker.allow_entry(book,5994000,"1")
    with pytest.raises(HTTPException):
        broker.allow_entry(book,5994000)
    order["filled"]=1
    with pytest.raises(HTTPException):
        broker.allow_entry(book,5994000,"1")


def test_receipt_clock_and_retrospective_separation(client,monkeypatch):
    monkeypatch.setattr(intelligence.p,"now",lambda:1700000000000)
    fact = intelligence.Fact(venue="NSE",symbol="TEST",kind="NEWS",title="Release",
                             source="https://example.org",published="2023-01-01T10:00:00+05:30")
    intelligence.ingest(intelligence.Batch(items=[fact]))
    assert not intelligence.facts("NSE",1699999999999)
    assert len(intelligence.facts("NSE",1700000000000)) == 1
    assert len(intelligence.facts("NSE",1699999999999,clock="PUBLISHED")) == 1


def test_reconciliation_survives_reopen_and_never_regresses(client):
    key="a"*32
    command=dict(venue="NSE",symbol="TEST",action="ENTRY",order="",side="BUY",quantity=50)
    with db.transaction() as conn:
        conn.execute("INSERT INTO desk_command VALUES(?,?,?,?,'UNKNOWN',NULL)",
                     (key,"user",0,json.dumps(dict(command=command,price=500))))
    order=dict(id="7",tag=key[:20],exchange="NSE",symbol="TEST",product="MIS",side="BUY",
               quantity=50,filled=20,status="OPEN",price=500)
    def apply(*orders):
        broker.reconcile(dict(binding="user",orders=orders))
        return db.one("SELECT status,proof FROM desk_command WHERE id=?",(key,))
    assert apply()["status"] == apply(order,order)["status"] == "UNKNOWN"
    saved=apply(order)
    assert saved["status"]=="OPEN" and json.loads(saved["proof"])["filled"]==20
    assert apply(dict(order,filled=2))==saved
    assert apply(dict(order,status="CANCELLED"))["status"]=="CANCELLED"
    assert apply(order)["status"]=="CANCELLED"
