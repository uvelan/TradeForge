"""Check every publicly addressable guide and the no-future knowledge exercise contract."""
from graphlib import TopologicalSorter
import hashlib
import re

from fastapi import HTTPException
import pytest

from research_backend.app import curriculum as c, curriculum_routes as routes, method_catalog as catalog
from research_backend.app.markets.contracts import digest


def test_screen_review_is_private_and_bound_to_link_and_revision():
    from scripts.verify_curriculum import pending
    item = dict(revision="a"*64,link="/#journal/demo/"+"a"*64,observation="")
    screens = {"demo":item}
    done = dict(item,observation="F1 opened the verified lesson from the disabled control.")
    assert pending(screens,{"demo":done})==[]
    for row in (item,dict(done,observation=" "),dict(done,link="/"),dict(done,revision="b"*64)):
        assert pending(screens,{"demo":row})==["demo"]
    with pytest.raises(ValueError):
        pending(screens,{"unrelated":done})


def test_public_sources_and_rule_registries_match_the_published_inventory():
    from scripts import journal_inventory as index
    rows = catalog._inventory()
    for source,pin in catalog._sources().items():
        raw = (index.ROOT/source).read_bytes().replace(b"\r\n",b"\n")
        assert hashlib.sha256(raw).hexdigest()==pin,source
    actual = {item["id"]:index.fingerprint(item) for item in (*index.backend(),*index.topics())}
    assert actual=={key:row["digest"] for key,row in rows.items()
                    if not row["source"].startswith("frontend/src/")}
    assert catalog.lesson("indicator.sma")["playback_digest"]==catalog._sources()["research_backend/app/indicator_demo.py"]


def test_all_public_lessons_have_examples_exercises_and_revision_links():
    report = c.coverage()
    assert report["total"]>2700 and report["observation"]==6
    assert report["missing"]==0 and report["order_authority"] is False
    assert all(n==report["total"] for n in report["counts"].values())
    graph = {}
    searchable = {item["id"]:(item,names) for item,names,_ in catalog._searchable()}
    for row in report["rows"]:
        key = row["id"]
        assert re.fullmatch("[a-zA-Z0-9._:/-]{1,180}",key)
        lesson = catalog.lesson(key)
        found,names = searchable[key]
        assert found["revision"]==row["revision"] and found["market"]==lesson["market"]
        assert all(catalog._words(name) in names for name in [key,*lesson["aliases"]])
        assert lesson["id"]==key and lesson["revision"]==row["revision"]
        assert row["link"]=="/#journal/"+key+"/"+lesson["revision"]
        assert lesson["source_digest"]==catalog._sources()[lesson["source"]]
        graph[key] = lesson["prerequisites"]
        demo,options = c.quiz(key,row["revision"])
        assert c.valid(demo) and digest(demo)==lesson["exercise"]
        assert len(set(options))==2 and demo["correct"] in options
        assert "correct" not in lesson["walkthrough"] and "explain" not in lesson["walkthrough"]
    assert set(TopologicalSorter(graph).static_order())==set(graph)


@pytest.mark.parametrize("key",["indicator.sma","strategy.crt_phase7","trade.rr","data.ohlc",
    "alert.event.paper.close","outcome.markets.forward.no_book","coach.context","builder.v2.indicators.smt"])
def test_blind_endpoint_has_no_answer_until_a_checked_submission(key):
    item = catalog.lesson(key)
    question = routes.question(key,item["revision"])
    assert set(question)=={"mode","revision","id","question","options","order_authority","unit","inputs"}
    assert question["inputs"]==item["walkthrough"]["inputs"]
    assert question["mode"]=="SYNTHETIC" and not question["order_authority"]
    with pytest.raises(HTTPException):
        routes.question(key,"f"*64)
    results = [routes.answer(routes.Answer(id=key,revision=item["revision"],confidence=4,
                    reasoning="Use observed facts",choice=i)) for i in range(2)]
    assert sum(r["correct"] for r in results)==1
    for i,result in enumerate(results):
        assert (question["options"][i]==result["expected"])==result["correct"]
        assert result["feedback"] and result["review_on"] and not result["order_authority"]


def test_chart_playback_is_pinned_and_rejects_unrelated_lessons():
    key = "indicator.sma"
    revision = catalog.lesson(key)["revision"]
    frame = routes.indicator_demo(key,revision,2)
    assert frame["series"] and frame["mode"]=="SYNTHETIC" and frame["order_authority"] is False
    assert frame["revision"]==revision and frame["id"]==key and frame["step"]==2
    for item,pin in ((key,"0"*64),("trade.rr",catalog.lesson("trade.rr")["revision"])):
        with pytest.raises(HTTPException):
            routes.indicator_demo(item,pin,0)


def test_holes_in_a_script_are_rejected_and_stale_references_cannot_be_submitted():
    item = catalog.lesson("indicator.ema")
    demo,_ = c.quiz(item["id"],item["revision"])
    assert not c.valid(dict(demo,steps=demo["steps"][:2]))
    assert not c.valid(dict(demo,correct=demo["incorrect"]))
    assert not c.valid(dict(demo,inputs=[]))
    with pytest.raises(HTTPException):
        routes.question("saved.private","0"*64)
    with pytest.raises(ValueError):
        routes.Answer(id=item["id"],revision=item["revision"],choice=True,confidence=5,reasoning="x")


def test_coverage_filters_preserve_a_stable_total():
    report = routes.coverage("screen",0)
    assert report["matches"]==report["screen_review"] and len(report["rows"])==20
    assert all(row["screen_review"] for row in report["rows"])
    assert not routes.coverage("gaps",0)["rows"]
    assert routes.coverage("observation",0)["matches"]==6
