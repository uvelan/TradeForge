import pytest
from test_v5_india_identity import notice, snapshot

from research_backend.app.india_news.collect import Grant, Page, Request, collect


def request(source="nse", channel="NSE", venue="NSE", **changes):
    grant = Grant(
        profile="india",
        source=source,
        channel=channel,
        venue=venue,
        epoch=1,
        expires_ms=150,
        fetch=True,
        cache=True,
        display=True,
        model=False,
        link_only=False,
        enabled=True,
    )
    return Request(
        **(
            dict(id="request-" + source, grant=grant, lease=1, start_ms=0, end_ms=100, keys=("issuer",), archive=False)
            | changes
        )
    )


def page(req, records=None, **changes):
    return Page(
        **(
            dict(
                request=req.id,
                delivery="delivery",
                lease=1,
                position=5,
                index=1,
                count=1,
                total=1,
                covered=req.keys,
                records=(notice(source=req.grant.source, venue=req.grant.venue, archival=req.archive),)
                if records is None
                else records,
            )
            | changes
        )
    )


def test_missing_repeated_empty_and_retried_pages():
    req = request(keys=("issuer", "two"))
    first = page(req, count=2, covered=("issuer",))
    second = page(req, (), count=2, index=2, delivery="two", covered=("two",))

    def run(*pages):
        return collect(req, pages, snapshot(), now_ms=101)

    assert run().coverage.state == "partial"
    assert run(first).coverage.affected == ("two",)
    assert run(first, first).coverage.state == "partial"
    assert run(first, first, second) == run(second, first)
    assert run(first, second).coverage.state == "complete"
    assert run(first, second, first.model_copy(update={"delivery": "third"})).coverage.state == "partial"
    assert run(page(req, (), total=None)).coverage.state == "partial"
    assert run(page(req, (), total=0)).coverage.state == "verified_empty"
    with pytest.raises(ValueError):
        run(first, first.model_copy(update={"position": 6}))
    for change in (dict(lease=2), dict(position=101), dict(request="other")):
        with pytest.raises(ValueError):
            run(first.model_copy(update=change))


def test_isolated_feed_states_and_permissions():
    for channel in ("statements", "quotes"):
        assert (
            collect(request(channel, channel), (), snapshot(), now_ms=100, failure="delayed").coverage.state
            == "delayed"
        )
    for channel in ("RBI-press", "RBI-notices", "NSE", "BSE", "issuer", "Upstox"):
        venue = "BSE" if channel == "BSE" else "NSE"
        snap = snapshot(venue=venue)
        req = request(channel, channel, venue)
        if channel == "RBI-notices":
            req = req.model_copy(update={"grant": req.grant.model_copy(update={"fetch": False})})
        batch = collect(req, (page(req),), snap, now_ms=100)
        assert batch.coverage.state == ("stopped" if channel == "RBI-notices" else "complete")
    for change in [dict(cache=False), dict(enabled=False), dict(epoch=2)]:
        req = request(grant=request().grant.model_copy(update=change))
        assert not collect(req, (page(req),), snapshot(), now_ms=101).records
    req = request(grant=request().grant.model_copy(update={"link_only": True}))
    assert collect(req, (page(req),), snapshot(), now_ms=101).records[0].title == "Link only"
    assert not req.grant.allows(snapshot(), 101, "model")
    assert collect(req, (page(req, (notice(published_ms=None),)),), snapshot(), now_ms=101).coverage.state == "partial"
    with pytest.raises(ValueError):
        request("upstox", "Upstox", keys=tuple(str(i) for i in range(31)))


@pytest.mark.parametrize("channel", ["issuer", "Upstox", "quotes", "statements"])
def test_empty_unrelated_interval_does_not_cover_target(channel):
    req = request(channel, channel, keys=("other",))
    with pytest.raises(ValueError):
        collect(req, (page(req, (), total=0),), snapshot(), now_ms=101)
