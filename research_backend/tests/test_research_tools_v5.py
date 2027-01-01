import ast
from pathlib import Path

import pytest

from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot
from research_backend.app.research_tools import PREVIEW, Cell, Projection, Request, Unavailable
from research_backend.app.research_tools.forex import Forex
from research_backend.app.research_tools.india import India


def projected(kind, name):
    scope = Scope(
        venue="NSE" if kind is India else "FX",
        subject="ABC",
        horizon="ownership" if kind is India else "session",
        cutoff_ms=30,
    )
    s = Snapshot(
        scope=scope,
        profile="read",
        principal="test",
        id="s1",
        position=4,
        epochs=Epochs(**dict.fromkeys(Epochs.model_fields, 1)),
        expires_ms=60,
    )
    r = Request(
        snapshot=s,
        tool=name,
        subject=scope.subject,
        reference="tape",
        purpose="sandbox" if name in PREVIEW else "research",
    )
    cell = Cell(name=sorted(kind.tools[name])[0], value=1, source="ref", available_ms=29, scope=scope)
    return Projection(
        request=r,
        fields=(cell,),
        expires_ms=50,
        resolved_ms=30 if name in kind.resolved else None,
        dataset="synthetic",
        access="model",
    )


def test_equivalent_saved_surfaces():
    tree = ast.parse((Path(__file__).parents[2] / "scripts" / "research_mcp.py").read_text(encoding="utf-8"))
    assert {fn.name for fn in tree.body if isinstance(fn, ast.FunctionDef) and fn.decorator_list} == India.tools.keys()


@pytest.mark.parametrize("kind,name", [(kind, n) for kind in (India, Forex) for n in kind.tools])
def test_sealed_projection(kind, name):
    p = projected(kind, name)
    r = p.request

    def book(row=p, valid=lambda _: True):
        return kind(r.snapshot, (r,), (row,), valid, lambda: 40, budget=1)

    cat = book()
    assert cat.read(r) == p
    with pytest.raises(Unavailable):
        cat.read(r)
    for change in (
        dict(expires_ms=40),
        dict(access="display"),
        dict(fields=p.fields * 2),
        dict(resolved_ms=31),
        dict(fields=(p.fields[0].model_copy(update={"available_ms": 31}),)),
        dict(fields=(p.fields[0].model_copy(update={"name": "future_profit"}),)),
        dict(
            fields=(p.fields[0].model_copy(update={"scope": r.snapshot.scope.model_copy(update={"subject": "OTHER"})}),)
        ),
    ):
        with pytest.raises(Unavailable):
            book(p.model_copy(update=change)).read(r)
    for other in [
        r.model_copy(update={"subject": "account"}),
        r.model_copy(update={"tool": "dispatch"}),
        r.model_copy(update={"snapshot": r.snapshot.model_copy(update={"profile": "other"})}),
    ]:
        with pytest.raises(Unavailable):
            book().read(other)
    it = iter((True, False))
    for valid in (lambda _: False, lambda _: next(iter(())), lambda _: next(it)):
        with pytest.raises(Unavailable):
            book(valid=valid).read(r)
    if name in PREVIEW:
        with pytest.raises(Unavailable):
            book(p.model_copy(update={"dataset": "historical"})).read(r)


def test_expires_during_rights_check():
    row = projected(India, "analyze_news")
    req = row.request
    times = iter([35, 35, 40, 60])
    cat = India(req.snapshot, (req,), (row,), lambda _: True, lambda: next(times))
    with pytest.raises(Unavailable):
        cat.read(req)
