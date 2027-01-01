import pytest
from test_v5_india_read import notice, snapshot, view

from research_backend.app.research_tools import Request
from research_backend.app.research_tools.india import news


def test_full_consumer_parity(monkeypatch):
    from research_backend.app.india_news import read

    snap = snapshot()
    req = Request(snapshot=snap, tool="analyze_news", subject=snap.scope.subject, purpose="research", reference=snap.id)
    rows = (notice(),) + tuple(notice(item=f"i{i}", exchange_id="other") for i in range(513))
    direct = view(rows, purpose="model")
    import test_v5_india_read as helpers

    def tool(s, *args, **kwargs):
        assert s == snap
        kwargs.pop("purpose")
        return news(req, *args, **kwargs)

    monkeypatch.setattr(helpers, "project", tool)
    assert read.project is not tool
    projected = view(rows)
    assert projected == view((notice(),))
    retracted = notice(change="retracted", predecessor="v1", version="v2")
    amended = view((notice(), retracted, notice(item="surviving")))
    assert {c.name: c.value for c in amended.fields}["conflicts"] == 1
    assert projected.fields[0].value == len(direct.evidence.claims) == 1
    with pytest.raises(PermissionError):
        view(rows, authority=lambda: (snap, (), 100))
