"""Dated simulation research. No network, execution, or active holdings."""
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
import pytest

from research_backend.app import db, holdings, investment as inv, invest_example
from research_backend.app.markets import company_history, providers, tape
from research_backend.app.markets.company_evidence import Batch


def records(rows):
    return [{k:v for k,v in row.items() if k not in ("received_ms","id")} for row in rows]


@pytest.fixture
def desk(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DATABASE",tmp_path/"research.db")
    db.initialize()
    for name in ("env","client","read"):
        monkeypatch.setattr(providers,name,lambda *_:pytest.fail("Provider access"))
    book,study,versions = invest_example.build()
    now = holdings._day_end(study.day)
    monkeypatch.setattr(providers,"now",lambda:now)
    for issuer,items in versions.items():
        company_history.import_records(Batch(issuer_id=issuer,permitted=True,records=records(items)))
    head = None
    for event in book.commands.values():
        view = holdings.apply(holdings.Apply(portfolio=study.portfolio,expected_head=head,consent=True,event=event))
        head = view["head"]
    study = study.model_copy(update={"head":head})
    yield study,versions
    for table in ("market_ticket","market_ticket_event","market_quote","desk_forward"):
        assert not db.rows("SELECT * FROM "+table)


def test_hypothetical_proposal_and_performance():
    report = inv.example()
    assert report["mode"]=="SYNTHETIC" and report["order_authority"] is False
    proposal = report["proposal"]
    assert proposal["status"]=="PROPOSED"
    assert [r["delta"] for r in proposal["rows"]]==[-5,25]
    assert proposal["fees"]==579 and proposal["turnover"]==252500
    assert proposal["before"]["nav"]==1009500
    assert proposal["after"]["nav"]==1008921
    assert proposal["after"]["available"]==599100 and proposal["after"]["unsettled"]==52321
    assert report["performance"]["gain"]==9500 and report["performance"]["excess_bps"]==50
    assert report["screen"][0]["metrics"]["revenue_growth_bps"]==2000
    assert report["screen"][0]["sector_peers"][0]["issuer"]=="BRAVO"
    blocked = inv.example(True)["proposal"]
    assert blocked["status"]=="BLOCKED" and {"ISSUER_LIMIT","SECTOR_LIMIT"}<=set(blocked["reasons"])


def test_save_retry_after_correction_and_protected_history(desk):
    study,series = desk
    before = holdings.current(study.portfolio)
    report = inv.preview(study)
    assert report["proposal"]["status"]=="PROPOSED"
    req = inv.Save(study=study,receipt=report["receipt"],consent=True)
    with ThreadPoolExecutor(2) as workers:
        first,second = workers.map(inv.save,[req,req])
    assert first==second
    rows = inv.journal(study.portfolio)["items"]
    assert len(rows)==1
    original = report["screen"][0]["metrics"]["filing_id"]
    edit = records(series["ALPHA"])[-1]
    edit.update(replaces=original,values=edit["values"]|{"net_income":12000000})
    company_history.import_records(Batch(issuer_id="ALPHA",permitted=True,records=[edit]))
    updated = inv.preview(study)
    assert updated["receipt"]!=report["receipt"]
    assert updated["screen"][0]["metrics"]["net_income"]==12000000
    assert inv.save(req)==first
    assert inv.journal(study.portfolio,first["id"])==first
    assert inv.journal(study.portfolio)["items"]==rows
    assert holdings.current(study.portfolio)==before
    with pytest.raises(HTTPException):
        inv.journal("another",first["id"])
    with pytest.raises(HTTPException):
        with db.transaction() as conn:
            tape.read_report(conn,first["id"])


def test_new_evidence_invalidates_a_pending_save(desk):
    study,series = desk
    report = inv.preview(study)
    edit = records(series["BRAVO"])[-1]
    edit.update(replaces=report["screen"][1]["metrics"]["filing_id"],values={"revenue":123})
    company_history.import_records(Batch(issuer_id="BRAVO",permitted=True,records=[edit]))
    with pytest.raises(HTTPException):
        inv.save(inv.Save(study=study,receipt=report["receipt"],consent=True))
    result = inv.preview(study)
    assert "VALUATION_UNKNOWN" in result["screen"][1]["reasons"]
    assert result["proposal"]["rows"][1]["delta"]==0
    assert inv.journal(study.portfolio)["items"]==[]


def test_incomplete_scope_and_changed_prices_rejected(desk):
    study,_ = desk
    app = FastAPI()
    app.include_router(inv.router)
    with TestClient(app) as client:
        body = study.model_dump()
        rows = body["rows"]
        for edits in ({"head":"0"*64},{"order_authority":True},{"rows":rows[1:]},{"rows":rows*2},
                      {"rows":[rows[0]|{"price":10001}]},{"rows":[rows[0]|{"review":study.day}]},
                      {"rows":[rows[0]|{"source":"https://example.org/private?key=secret"}]},
                      {"benchmark":body["benchmark"]|{"currency":"USD"}}):
            response = client.post("/investment/preview",json=body|edits)
            assert response.status_code in (409,422) and "secret" not in response.text
        assert client.post("/investment/preview",json=body).headers["Cache-Control"]=="no-store"
        assert client.post("/investment/save",json=dict(study=body,receipt="1"*64,consent=False)).status_code==422


def test_investment_marks_require_an_elapsed_close(desk,monkeypatch):
    study,_ = desk
    # The policy also applies to a day entered on the current simulation date.
    book,example,versions = invest_example.build()
    with pytest.raises(HTTPException,match="completed exchange"):
        inv._report(None,book,example,holdings._day_end(example.day)-12*3600000,versions)
    report = inv.preview(study)
    assert report["proposal"]["hypothetical"] and report["proposal"]["executable"] is False
    assert report["screen"][1]["mark_source"]=="MANUAL_ASSUMPTION"
    assert report["screen"][1]["price_verified"] is False


def test_closed_swing_activity_excluded_from_investment_returns():
    book,study,versions = invest_example.build()
    book.commands["old"] = dict(venue="BSE",kind="SIGNAL",horizon="SWING")
    with pytest.raises(HTTPException,match="swing activity"):
        inv._report(None,book,study,holdings._day_end(study.day),versions)


def test_final_sale_cannot_count_before_close():
    book,study,versions = invest_example.build()
    day = "2026-02-05"
    for fields in (
        dict(kind="SIGNAL",day=study.day,isin=study.rows[0].isin,horizon="INVEST",period="D1",
             side="SELL",quantity=20,limit=9500),
        dict(kind="SESSION",day=day,open=10500,high=10600,low=10300,close=10500)):
        e = holdings.EVENT.validate_python(dict(key="final"+fields["kind"],venue="NSE",symbol="ALPHA",**fields))
        stamp = holdings._day_end(e.day)
        book.append(e,holdings._evidence(None,e,stamp,book.state),stamp)
    assert not book.view()["positions"]
    study = study.model_copy(update=dict(head=book.head,day=day,benchmark=None))
    with pytest.raises(HTTPException,match="completed exchange"):
        inv._report(None,book,study,holdings._day_end(day)-12*3600000,versions)
    assert inv._report(None,book,study,holdings._day_end(day),versions)["proposal"]["before"]["unsettled"]==210000


def test_missing_split_and_superseded_receipt():
    book,study,versions = invest_example.build()
    row = study.rows[0]
    actions = versions[row.issuer]+[dict(kind="ACTION",isin=row.isin,ex_date="2026-02-05",key="split",id="1"*64)]
    inv._actions(book,row,actions,study.day)
    with pytest.raises(HTTPException,match="current corporate action"):
        inv._actions(book,row,actions,"2026-02-05")
    asset = next(iter(book.state["assets"].values()))
    book.state["actions"]["split"] = dict(identity=asset["identity"],quantity=20,ref="1"*64)
    inv._actions(book,row,actions,"2026-02-05")
    actions.append(actions[-1]|{"id":"2"*64})
    with pytest.raises(HTTPException,match="superseded"):
        inv._actions(book,row,actions,"2026-02-05")


def test_gross_flows_and_fee_survive_a_round_trip():
    book = holdings._Book("flow")
    for key, day, fields in [
        ("start","2026-02-03",dict(kind="OPEN",inr=10_000,usd=1000)),
        ("in","2026-02-04",dict(kind="CONVERT",source="USD",amount=10,rate_num=80,rate_den=1,fee=0)),
        ("out","2026-02-04",dict(kind="CONVERT",source="INR",amount=800,rate_num=80,rate_den=1,fee=5)),
        ("end","2026-02-05",dict(kind="ADVANCE"))]:
        event = holdings.EVENT.validate_python(dict(key=key,day=day,**fields))
        book.append(event,{},holdings._day_end(day))
    benchmark = inv.Benchmark(name="Example",source="https://example.org/test",currency="INR",basis="TOTAL_RETURN",
        points=[dict(day=d,value=10000) for d in book.inr_closes])
    result = inv._performance(book,benchmark)
    assert result["deposits"]==result["withdrawals"]==800
    assert result["gain"]==-5 and result["net_flow"]==0
    benchmark.points.pop(1)
    with pytest.raises(HTTPException,match="transfer date"):
        inv._performance(book,benchmark)
