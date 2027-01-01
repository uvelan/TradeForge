import pytest
from test_v5_fx_read import Fixture, batch, fact, grant, snapshot, view

from research_backend.app.research_tools import Request
from research_backend.app.research_tools.forex import Forex, macro


def test_model_projection_and_recheck():
    f = Fixture()
    f.observe(batch(pos=1, ms=30, facts=(fact(pos=1),)))
    s = snapshot()
    req = Request(snapshot=s, tool="macro", subject=s.scope.subject, reference=s.id, purpose="research")
    display = view(f, s)
    row = macro(req, f.book, lambda _: grant(f, s, model=True), lambda: 120)
    result = Forex(s, (req,), (row,), lambda _: True, lambda: 120).read(req)
    assert result.fields[0].value == len(display.evidence.claims) == 1
    assert result.fields[2].value == int(display.gate != "clear")
    changes = iter([True, False])
    with pytest.raises(PermissionError):
        macro(req, f.book, lambda _: grant(f, s, model=next(changes)), lambda: 120)
    with pytest.raises(PermissionError):
        macro(req, f.book, lambda _: grant(f, s), lambda: 120)
