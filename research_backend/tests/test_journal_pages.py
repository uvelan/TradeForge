import base64
import json

from research_backend.app.db import transaction
from research_backend.tests.test_chart_snapshot_lanes import png_bytes


def test_full_history_before_filters_limit_and_cursor(client, plan):
    trade = client.post("/api/trades", json=plan).json()
    first = client.post("/api/journal", json=dict(kind="CHART",title="Older CAFÉ record",content="Checked the chart",
        tags=["rare-word"],plan_reference={"trade_id":trade["id"],"version":1})).json()["id"]
    with transaction() as db:
        db.executemany("INSERT INTO journal_entries VALUES(?,?,?,?,?,?)",
            [(f"Q-{i:05}", "Q", i, "Later question", "Read again", "2099-01-01T00:00:00Z") for i in range(1,501)])
    def page(**params):
        r=client.get("/api/journal/page",params=params)
        assert r.status_code==200,r.text
        return r.json()
    top=page(limit=100)
    assert top["total"]==top["matching"]==501
    assert top["choices"]["instrument"]==["EURUSD"] and top["choices"]["category"]==["CHART","Q"]
    ids=[]
    while True:
        ids.extend(x["id"] for x in top["items"])
        if not top["next_cursor"]: break
        top=page(cursor=top["next_cursor"],limit=100)
    assert ids==[f"Q-{i:05}" for i in range(500,0,-1)]+[first]
    combined=dict(instrument="EURUSD",category="CHART",session="LONDON",setup=plan["setup"],decision="Plan",q="RARE-WORD")
    selected=page(**combined)
    assert (selected["total"],selected["matching"],[e["id"] for e in selected["items"]])==(501,1,[first])
    assert page(**{**combined,"category":"Q"})["matching"]==0
    assert page(q="café")["items"][0]["id"]==first
    assert client.get("/api/journal/page",params={"cursor":"invalid"}).status_code==422
    assert client.get("/api/journal/page",params={"limit":101}).status_code==422


def test_pass_requires_writer_provenance_and_plan_conflicts_are_unknown(client,plan):
    snap=client.post("/api/chart-snapshots",json=dict(png=base64.b64encode(png_bytes()).decode(),
        symbol="EURUSD",source="DEMO",timeframe="M5")).json()["id"]
    trade=client.post("/api/trades",json=plan).json()["id"]
    base=dict(kind="CHART",title="No trade · EURUSD",snapshot_id=snap,content="Reason to wait",tags=["no-trade"])
    def create(**changes):
        r=client.post("/api/journal", json={**base,**changes})
        assert r.status_code==201,r.text
        return r.json()["id"]
    passed=create(origin="CHART_PASS")
    manual=create()
    question=create(kind="Q",snapshot_id=None)
    ambiguous=create(plan_reference={"trade_id":trade,"version":1})
    linked=create(plan_reference={"trade_id":trade,"version":1},tags=[])
    with transaction() as db:
        db.execute("INSERT INTO journal_entries VALUES(?,?,?,?,?,?)",("CHART-90000","CHART",90000,base["title"],base["content"],"2025-11-13"))
        db.execute("INSERT INTO journal_entry_context VALUES(?,?)",("CHART-90000",json.dumps({"snapshot_id":snap,"tags":["no-trade"]})))
    detail=client.get("/api/journal/entries/"+passed).json()
    assert "journal_origin" not in detail and detail["tags"]==["no-trade"]
    markdown=client.get("/api/journal/download").content
    entries=client.get("/api/journal/page").json()["items"]
    outcomes={e["id"]:e.get("decision_summary",{}).get("kind") for e in entries}
    assert outcomes=={passed:"Pass",manual:None,question:None,ambiguous:None,linked:"Plan","CHART-90000":"Pass"}
    assert not any(e.get("decision_summary",{}).get("can_reopen") for e in entries)
    assert client.get("/api/chart-snapshots/"+snap+"/image").content==png_bytes()
    assert client.get("/api/journal/download").content==markdown

def test_facet_choices_are_bounded_and_reachable(client,plan):
    trade=client.post("/api/trades",json=plan).json()["id"]
    with transaction() as db:
        for i in range(2,53):
            db.execute("INSERT INTO plan_versions VALUES (?,?,?,?,?)",
                       (f"P-{i}",trade,i,json.dumps({**plan,"setup":f"Setup {i:02d}"}),"2099"))
            entry=f"CHART-{i:05d}"
            db.execute("INSERT INTO journal_entries VALUES (?,?,?,?,?,?)",(entry,"CHART",i,"Plan","Observation","2099"))
            db.execute("INSERT INTO journal_entry_context VALUES (?,?)",
                       (entry,json.dumps({"plan_reference":{"trade_id":trade,"version":i}})))
    first=client.get("/api/journal/page",params={"limit":1}).json()
    assert len(first["items"])==1 and len(first["choices"]["setup"])==50
    rest=client.get("/api/journal/choices",params={"field":"setup","after":first["choice_after"]["setup"]}).json()
    assert rest=={"items":["Setup 52"],"next":None}
    assert client.get("/api/journal/page",params={"setup":"Setup 52"}).json()["matching"]==1

def test_pass_corrections_follow_the_original_capture(client,plan):
    def capture(symbol):
        return client.post("/api/chart-snapshots",json=dict(png=base64.b64encode(png_bytes()).decode(),
            symbol=symbol,source="DEMO",timeframe="M5")).json()["id"]
    original,other=capture("EURUSD"),capture("GBPUSD")
    trade=client.post("/api/trades",json=plan).json()["id"]
    fields=dict(kind="CHART",title="No trade · EURUSD",snapshot_id=original,content="Original reason",tags=["no-trade"])
    def add(**changes):
        r=client.post("/api/journal",json={**fields,**changes})
        assert r.status_code==201,r.text
        return r.json()["id"]
    def listed(q):
        return client.get("/api/journal/page",params={"decision":"Pass","q":q}).json()["items"]
    root=add(origin="CHART_PASS")
    first=add(supersedes=root,content="First corrected reason")
    second=add(supersedes=first,content="Second corrected reason")
    assert [(e["id"],e["supersedes"],e["snapshot_id"]) for e in listed("corrected reason")]==[
        (second,first,original),(first,root,original)]
    assert listed("Original reason")[0]["id"]==root
    wrong_capture=add(supersedes=second,snapshot_id=other)
    switched_back=add(supersedes=wrong_capture)
    another=add(origin="CHART_PASS")
    wrong_plan=add(supersedes=another,plan_reference={"trade_id":trade,"version":1},tags=[])
    note=add();note_revision=add(supersedes=note)
    question=add(kind="Q",snapshot_id=None)
    all_rows=client.get("/api/journal/page").json()["items"]
    for entry in (wrong_capture,switched_back,wrong_plan,note,note_revision,question):
        assert "decision_summary" not in next(e for e in all_rows if e["id"]==entry)
