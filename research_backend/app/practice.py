"""Read-only instruction and isolated, append-only learner answers. No trading commands."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field, model_validator

from . import db, method_notes as notes, paper_budget, practice_cases, practice_live
from .markets import providers
from .markets.contracts import Input, check, digest

router = APIRouter(prefix="/practice",route_class=notes._PrivateRoute)
STUDY = notes.PREFIX+"practice/"
ATTEMPTS = STUDY+"attempt/"
Case = Literal["fx","india","investment","agent"]
Variant = Literal["A","B","C"]
Step = Annotated[int,Query(ge=0,le=99)]
Method = Literal["indicator.fair_value_gap","cash.signal.trend","cash.signal.vwap",
                 "invest.split","agent.abstain","trade.rr"]


class Response(Input):
    command_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    case: Case
    variant: Variant
    step: int = Field(ge=0,le=99)
    revision: notes.Key
    choice: str = Field(min_length=1,max_length=240)
    confidence: int = Field(ge=0,le=100)
    reasoning: str = Field(min_length=1,max_length=1500)
    tags: list[notes.Tag] = Field(default_factory=list,max_length=12)
    next_review: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

    @model_validator(mode="after")
    def fields(self):
        if self.next_review:
            date.fromisoformat(self.next_review)
        if (any(not tag.isprintable() or "," in tag for tag in self.tags)
                or len({tag.casefold() for tag in self.tags}) != len(self.tags)
                or any(ord(c)<32 and c not in "\n\r\t" for c in self.reasoning)):
            raise ValueError("Check the practice response")
        return self


def _frame(case, variant, step, reveal):
    frame = practice_cases.frame(case,variant,step,revealed=reveal)
    check(frame["order_authority"] is False and frame["mode"]=="SYNTHETIC"
          and frame["id"]==case and frame["variant"]==variant and 0<=frame["step"]<=step
          and 0<=frame["decision_step"]<frame["count"]<=100,"Lesson data unavailable",409)
    if not reveal or frame["step"]<frame["decision_step"]:
        check(frame["step"]<=frame["decision_step"] and "answer" not in frame and
              "explanation" not in frame,"Lesson timeline unavailable",409)
    return frame


@router.get("")
def catalog():
    return dict(mode="SYNTHETIC",order_authority=False,items=practice_cases.cases())


@router.get("/frame")
def sample(case: Case, variant: Variant, step: Step, blind: bool = True):
    # Even guided selection lessons stop before disclosing the hypothetical outcome.
    check(blind or (variant=="A" and case!="agent"),"Submit this question to reveal the outcome",409)
    reveal = not blind
    check(step<_frame(case,variant,0,False)["count"],"Unknown lesson step",404)
    return _frame(case,variant,step,reveal)


def _get(conn, key):
    row = conn.execute("SELECT kind,payload FROM desk_report WHERE id=?", (key,)).fetchone()
    check(row and row[0].startswith(ATTEMPTS),"Practice receipt unavailable",404)
    return notes._decode(key,row[0],row[1])


def _summary(key, attempt):
    fields = attempt["response"]
    return dict(id=key,created_ms=attempt["created_ms"],case=fields["case"],variant=fields["variant"],
                title=attempt["title"],next_review=attempt["due"],decision_step=fields["step"])


def _view(key, attempt, step):
    check(0<=step<len(attempt["frames"]),"Unknown lesson step",404)
    frame = attempt["frames"][step]
    check(frame["step"]==step and frame["revision"]==attempt["response"]["revision"]
          and frame["order_authority"] is False,"Practice history inconsistent",409)
    # On rewind withhold even the learner's own later answer and annotations.
    result = dict(id=key,frame=frame,lesson_revision=attempt["lesson"]["revision"])
    if step>=attempt["response"]["step"]:
        result["response"] = attempt["response"]
        result["next_review"] = attempt["due"]
        if step==len(attempt["frames"])-1:
            result["lesson"] = attempt["lesson"]
    return result


@router.post("/submit")
def submit(req: Response):
    from .method_catalog import lesson
    body = req.model_dump()
    command = STUDY+"write/"+digest(req.command_id)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = notes._one(conn,command)
        if prior:
            key = prior[1]["attempt"]
            saved = _get(conn,key)
            notes._require(saved["response"]==body)
            return _view(key,saved,req.step)
        check(req.variant!="A" or req.case=="agent","Choose a blind practice case",409)
        question = sample(req.case,req.variant,req.step,True)
        check(req.step==question["decision_step"] and req.revision==question["revision"]
              and req.choice in question["choices"],"Reload the practice question",409)
        frames = [_frame(req.case,req.variant,i,True) for i in range(question["count"])]
        check(all(f["revision"]==req.revision and f["step"]==i for i,f in enumerate(frames)),
              "Practice timeline changed",409)
        method = lesson(question["method"])
        check(method and method["status"]=="LESSON","Lesson unavailable",409)
        latest = notes._page(conn,ATTEMPTS,notes.MAX_SEQ+1,1)
        seq = latest[0][1]["seq"]+1 if latest else 1
        notes._require(seq<=notes.MAX_SEQ)
        stamp = providers.now()
        due = req.next_review
        if not due and req.choice!=frames[req.step]["answer"]:
            today = datetime.fromtimestamp(stamp/1000,timezone(timedelta(hours=5,minutes=30))).date()
            due = (today+timedelta(days=1)).isoformat()
        attempt = dict(seq=seq,response=body,frames=frames,lesson=method,
                       title=method["title"],created_ms=stamp,due=due)
        key = notes._insert(conn,ATTEMPTS+f"{seq:016d}",stamp,attempt)
        notes._insert(conn,command,stamp,dict(attempt=key))
        return _view(key,attempt,req.step)


@router.get("/history")
def history(before: notes.Key | None = None):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        upper = _get(conn,before)["seq"] if before else notes.MAX_SEQ+1
        rows = notes._page(conn,ATTEMPTS,upper,21)
        return dict(items=[_summary(k,v) for k,v in rows[:20]],next=rows[19][0] if len(rows)>20 else None)


@router.get("/history/{key}")
def rewind(key: notes.Key, step: Step):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        return _view(key,_get(conn,key),step)


@router.get("/observe")
def observe(method: Method, identity: notes.Key | None = None, receipt: notes.Key | None = None):
    try:
        return practice_live.observe(method,identity,receipt)
    except (ValueError,KeyError,TypeError,IndexError,paper_budget.Blocked):
        raise HTTPException(409,"Observation unavailable. Check the current feed or choose a guided case.") from None
