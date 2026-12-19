"""Read-only teaching examples and frozen forward reports."""
from fastapi import APIRouter, Request

from . import holdings, db, study_evidence as store, walk_examples
from .markets.instrument_registry import Key
from .markets.contracts import check

router = APIRouter(prefix="/walk",route_class=holdings._PrivateRoute)


@router.get("/example")
def example(case: str="PASS"):
    check(case in walk_examples.CASES,"Select a walk-forward example")
    return dict(walk_examples.build(case),matched=True)


@router.get("")
def history(request: Request,before: Key | None=None):
    from . import walk_review
    state = getattr(getattr(request.app.state,"walk_worker",None),"health","OFF")
    with db.transaction() as conn:
        conn.execute("BEGIN")
        rows = store.scan(conn,walk_review.KIND,anchor=before,reverse=True,limit=21)
        items = []
        for key,raw in rows[:20]:
            data = store.read(key,walk_review.KIND,raw)
            items.append(dict(id=key,symbol=data["symbol"],venue=data["venue"],at_ms=data["at_ms"],
                              verdict=data["report"]["verdict"]))
        return dict(order_authority=False,state=state,items=items,next=rows[19][0] if len(rows)>20 else None)


@router.get("/{key}")
def detail(key: Key):
    from . import walk_review
    with db.transaction() as conn:
        conn.execute("BEGIN")
        doc,matched = walk_review.replay(conn,key)
    return dict(mode="FORWARD",digest=key,matched=matched,report=doc["report"],
                registered_ms=doc["registered_ms"],venue=doc["venue"],
                order_authority=False,promotion_authority=False)
