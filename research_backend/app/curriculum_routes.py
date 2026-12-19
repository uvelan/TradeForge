"""Read-only curriculum and blind evaluations, without parameters for any trading operation."""
from datetime import datetime,timedelta
from typing import Annotated,Literal

from fastapi import APIRouter,Query
from pydantic import Field

from . import curriculum,method_notes
from .markets.contracts import IST,Input,check
from .markets import providers

router = APIRouter(route_class=method_notes._PrivateRoute)


class Answer(Input):
    id: method_notes.Method
    revision: method_notes.Key
    choice: Annotated[int,Field(ge=0,le=1)]
    confidence: Annotated[int,Field(ge=1,le=5)]
    reasoning: Annotated[str,Field(min_length=1,max_length=500)]


@router.get("/indicator-demo")
def indicator_demo(id: method_notes.Method,revision: method_notes.Key,step: Annotated[int,Query(ge=0,le=3)]):
    from . import indicator_demo as playback,method_catalog
    check(id.startswith("indicator."),"Choose a chart study")
    entry = method_catalog.lesson(id)
    check(entry["revision"]==revision,"Reopen the updated lesson",409)
    try:
        frame = playback.chart(id,step)
    except ValueError:
        check(False,"Unavailable indicator stage")
    return dict(id=id,revision=revision,step=step,**frame)


@router.get("/quiz")
def question(id: method_notes.Method,revision: method_notes.Key):
    demo,options = curriculum.quiz(id,revision)
    return dict(mode="SYNTHETIC",id=id,revision=revision,order_authority=False,
                unit=demo["unit"],inputs=demo["inputs"],question=demo["check"],options=options)


@router.post("/quiz")
def answer(req: Answer):
    demo,options = curriculum.quiz(req.id,req.revision)
    right = options[req.choice]==demo["correct"]
    days = 7 if right and req.confidence>=4 else 3 if right else 1
    now = datetime.fromtimestamp(providers.now()/1000,IST).date()
    return dict(mode="SYNTHETIC",id=req.id,revision=req.revision,order_authority=False,
                correct=right,expected=demo["correct"],feedback=demo["explain"],
                tag="confirmed" if right else "revisit",review_on=(now+timedelta(days=days)).isoformat())


@router.get("/coverage")
def coverage(section: Literal["all","gaps","screen","observation"]="all",offset: int=Query(0,ge=0)):
    report = curriculum.coverage()
    rows = [row for row in report["rows"] if section=="all" or
            section=="gaps" and row["missing"] or section=="screen" and row["screen_review"] or
            section=="observation" and row["binding"]=="OBSERVATION"]
    return dict(report,rows=rows[offset:offset+20],matches=len(rows),offset=offset)
