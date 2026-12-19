"""Versioned synthetic teaching material. Public inventory only. No import of trading commands."""
from functools import lru_cache
from copy import deepcopy

from . import indicator_lessons, operator_lessons, practice_live
from .markets.contracts import check,digest
from .method_lessons import LESSONS

STRATEGIES = {"crt","builder","cash","daily","order","management","policy","risk","command","watch"}
TOPICS = {"market","data","metric","invest","agent","trade","operations","strategy","midnight","drawing"}


def generate(key,record):
    row = dict(record,id=key)
    group = key.split(".")[0]
    if group=="indicator":
        return indicator_lessons.lesson(row)
    if group in STRATEGIES:
        from . import strategy_lessons
        return strategy_lessons.lesson(row)
    if group in TOPICS:
        from . import topic_lessons
        return topic_lessons.lesson(row)
    return operator_lessons.lesson(row)


def valid(demo):
    def text(item):
        return type(item) is str and bool(item.strip())
    return (type(demo) is dict and all(text(demo.get(field)) for field in
            ("unit","pass_text","fail_text","check","correct","incorrect","explain"))
            and demo["correct"]!=demo["incorrect"] and demo["pass_text"]!=demo["fail_text"]
            and type(demo.get("steps")) is list and len(demo["steps"])==3 and all(map(text,demo["steps"]))
            and type(demo.get("inputs")) is list and 1<=len(demo["inputs"])<=30
            and all(type(i) is dict and text(i.get("label")) and text(i.get("value")) for i in demo["inputs"]))


def guide(key,record):
    result = generate(key,record)
    if not result:
        return None
    result = deepcopy(result)
    demo = result.pop("demo")
    check(valid(demo),"Invalid exercise",409)
    # The guided script is pinned in the immutable lesson, including for saved notes.
    # Only the question route supplies the quiz. Feedback stays on the server until submission.
    result["exercise"] = digest(demo)
    result["walkthrough"] = {field:demo[field] for field in ("unit","inputs","steps","pass_text","fail_text")}
    result["binding"] = "OBSERVATION" if key in practice_live.METHODS else "GUIDED_ONLY"
    return result


def quiz(key,revision):
    from . import method_catalog as library
    entry = library._current(key)
    check(entry["revision"]==revision,"Reopen the updated lesson",409)
    material = generate(key,library._inventory().get(key,{}))
    check(material and digest(material["demo"])==entry["exercise"],"Study version changed",409)
    demo = material["demo"]
    options = sorted([demo["correct"],demo["incorrect"]],key=lambda x:digest([revision,x]))
    return demo,options


@lru_cache(maxsize=1)
def coverage():
    from . import method_catalog as library
    rows = []
    inventory = library._inventory()
    for key in sorted(inventory.keys() | LESSONS.keys()):
        entry = library.lesson(key)
        record = inventory.get(key,{})
        settings = record.get("settings",{})
        demo = entry.get("walkthrough")
        link = "/#journal/"+key+"/"+entry["revision"]
        checks = dict(definition=all(entry.get(k) for k in ("summary","rule","limits","source_digest")),
                      example=bool(entry.get("example") and entry.get("near_miss") and
                                   entry["example"]!=entry["near_miss"]),
                      demo=bool(demo and len(demo["steps"])==3),practice=bool(entry.get("exercise")),
                      context_link=bool(entry["id"]==key and (not key.startswith("control.") or
                                        settings.get("link") in ("element","component"))))
        missing = [name for name,ok in checks.items() if not ok]
        rows.append(dict(id=key,revision=entry["revision"],link=link,missing=missing,
                         screen_review=key.startswith("control.") and bool(settings.get("needsReview")),
                         binding=entry.get("binding","UNAVAILABLE")))
    total = len(rows)
    counts = {name:sum(name not in row["missing"] for row in rows)
              for name in ("definition","example","demo","practice","context_link")}
    return dict(order_authority=False,total=total,counts=counts,rows=rows,
                screen_review=sum(r["screen_review"] for r in rows),
                missing=sum(bool(r["missing"]) for r in rows),
                observation=sum(r["binding"]=="OBSERVATION" for r in rows),
                digest=digest(rows),scope="PUBLIC",provider_evidence="UNVERIFIED")
