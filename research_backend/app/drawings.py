"""Versioned user annotations, scoped to one chart data context."""

import json
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from .db import one, transaction, utc_now
from .market import FRAME_MIN

router = APIRouter(prefix="/api/drawings")
Scope = Annotated[str, Query(pattern=r"^(MT5|MT5_SAVED|DUKASCOPY_SAVED|BINANCE_SPOT|DEMO):[a-zA-Z0-9._#+!-]{1,64}:[A-Z0-9]{2,4}$")]
Tool = Literal["horizontal", "vertical", "trend", "ray", "fib", "rectangle", "price-range", "time-range",
               "risk-reward", "entry", "stop", "target", "text", "session", "liquidity", "fvg", "smt", "measure"]
POINTS = {kind: 1 for kind in ("horizontal", "vertical", "entry", "stop", "target", "text")}


class Anchor(BaseModel):
    time: int = Field(ge=0, le=32_503_680_000)
    price: str = Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,10})?$")


class Drawing(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    kind: Tool
    fib_preset: Literal["range", "retrace", "extensions"] | None = None
    anchors: list[Anchor] = Field(min_length=1, max_length=3)
    label: str = Field(default="", max_length=120)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    visible: bool = True
    locked: bool = False
    created_at: int = Field(ge=0,le=32_503_680_000)
    updated_at: int = Field(ge=0,le=32_503_680_000)

    @model_validator(mode="after")
    def validate_points(self):
        if self.fib_preset and self.kind != "fib":
            raise ValueError("A Fibonacci preset needs a Fibonacci drawing")
        count = POINTS.get(self.kind, 3 if self.kind == "risk-reward" else 2)
        if len(self.anchors) != count:
            raise ValueError("Drawing anchor count does not match its tool")
        if self.kind == "risk-reward":
            entry, stop, target = (Decimal(point.price) for point in self.anchors)
            if not (stop < entry < target or target < entry < stop):
                raise ValueError("Stop and target must bracket entry")
        if self.kind == "fib" and Decimal(self.anchors[0].price) == Decimal(self.anchors[1].price):
            raise ValueError("Fibonacci anchors must differ in price")
        if self.kind == "ray" and self.anchors[0].time == self.anchors[1].time and Decimal(self.anchors[0].price) == Decimal(self.anchors[1].price):
            raise ValueError("Ray anchors must differ in time or price")
        if self.updated_at < self.created_at:
            raise ValueError("Drawing update precedes creation")
        return self


class LayerUpdate(Drawing):
    origin_frame: str | None = None


class DrawingUpdate(BaseModel):
    schema_version: Literal[1] = 1
    revision: int = Field(ge=0, le=2**31-2)
    items: list[LayerUpdate] = Field(max_length=100 * len(FRAME_MIN))


def instrument_books(db, scope):
    instrument = scope.rsplit(":", 1)[0]
    # Read only the latest immutable snapshot of each timeframe.
    books = {}
    for key in FRAME_MIN:
        row = db.execute("SELECT revision,payload FROM chart_drawing_versions WHERE scope=? ORDER BY revision DESC LIMIT 1",
                         (f"{instrument}:{key}",)).fetchone()
        books[key] = (row["revision"], json.loads(row["payload"])) if row else (0, [])
    return books


def instrument_snapshot(books, frame):
    return {"schema_version": 1, "revision": sum(rev for rev, _ in books.values()),
            "items": [{**item, "origin_frame": key} for key, (_, items) in books.items()
                      if key != frame for item in items] + books[frame][1]}


@router.get("")
def get_drawings(scope: Scope, shared: bool = False):
    frame = scope.rsplit(":", 1)[-1]
    if frame not in FRAME_MIN:
        raise HTTPException(422, "Unknown drawing timeframe")
    if shared:
        with transaction() as db:
            db.execute("BEGIN")
            return instrument_snapshot(instrument_books(db, scope), frame)
    row = one("SELECT revision,payload FROM chart_drawing_versions WHERE scope=? ORDER BY revision DESC LIMIT 1", (scope,))
    return {"schema_version": 1, "revision": row["revision"] if row else 0, "items": json.loads(row["payload"]) if row else []}


@router.post("")
def save_drawings(scope: Scope, update: DrawingUpdate, shared: bool = False):
    instrument, frame = scope.rsplit(":", 1)
    if frame not in FRAME_MIN:
        raise HTTPException(422, "Unknown drawing timeframe")
    if shared:
        with transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            books = instrument_books(db, scope)
            if sum(rev for rev, _ in books.values()) != update.revision:
                raise HTTPException(409, "Drawings changed in another window. Reload the drawing toolbox.")
            groups = {key: [] for key in FRAME_MIN}
            for item in update.items:
                key = item.origin_frame or frame
                if key not in groups:
                    raise HTTPException(422, "Unknown drawing timeframe")
                groups[key].append(item.model_dump(exclude={"origin_frame"}, exclude_none=True))
            for key, items in groups.items():
                if len(items) > 100 or len({item["id"] for item in items}) != len(items):
                    raise HTTPException(422, "Each timeframe supports up to 100 distinct drawings")
                revision, previous = books[key]
                if previous != items:
                    db.execute("INSERT INTO chart_drawing_versions VALUES(?,?,?,?)",
                               (f"{instrument}:{key}", revision+1, json.dumps(items, separators=(",",":")), utc_now()))
                    books[key] = (revision+1, items)
            return instrument_snapshot(books, frame)
    if len(update.items) > 100 or any(item.origin_frame for item in update.items):
        raise HTTPException(422, "Invalid single-timeframe drawing list")
    items = [item.model_dump(exclude={"origin_frame"}, exclude_none=True) for item in update.items]
    if len(set(item["id"] for item in items)) != len(items):
        raise HTTPException(422, "Duplicate drawing identity")
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        revision = db.execute("SELECT COALESCE(MAX(revision),0) FROM chart_drawing_versions WHERE scope=?",
                              (scope,)).fetchone()[0]
        if revision != update.revision:
            raise HTTPException(409, "Drawings changed in another window. Reload the drawing toolbox.")
        db.execute("INSERT INTO chart_drawing_versions VALUES(?,?,?,?)",
                   (scope, revision+1, json.dumps(items, separators=(",",":")), utc_now()))
    return {"schema_version": 1, "revision": revision+1, "items": items}
