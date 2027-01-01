import pytest
from test_v5_fx_collect import Fixture, batch
from test_v5_fx_identity import fact, snapshot

from research_backend.app.contracts_v2 import Scope
from research_backend.app.fx_news.read import Access, Quotes, Tick, project
from research_backend.app.markets.contracts import digest


def grant(f, snap, **updates):
    data = dict(
        snapshot=snap,
        historical_sources=frozenset(f.leases),
        current_sources=frozenset(f.leases),
        enabled=True,
        reconciled=True,
        native_base="clear",
        native_quote="clear",
        expires_ms=160,
    )
    return Access(**(data | updates))


def view(f, snap, **updates):
    return project(f.book, snap, lambda _: grant(f, snap, **updates), lambda: 120)


def test_asof_prior_actual_revisions_late_consensus_and_inverse_pair():
    f = Fixture()
    f.observe(batch("consensus", ms=20, pos=1, facts=(fact("forecast", 1, 20, value=9),)))
    f.observe(batch(pos=2, ms=30, facts=(fact(pos=2), fact("previous", 2, 30, value=7))))
    f.observe(
        batch(
            "consensus",
            ms=40,
            pos=3,
            scan="next",
            facts=(fact("forecast", 3, 40, value=11, status="amended", previous="v1", version="v2"),),
        )
    )
    f.observe(
        batch(
            pos=4,
            ms=60,
            scan="revision",
            facts=(
                fact(pos=4, ms=60, value=16, status="amended", version="v2", previous="v1"),
                fact("revised_previous", 4, 60, value=8),
            ),
        )
    )
    early = view(f, snapshot(cutoff=35))
    after = view(f, snapshot("USDEUR"))
    old = early.quote.releases[0]
    new = after.base.releases[0]
    assert old.first_actual == old.latest_actual == 12 and old.revised_previous is None
    assert (new.previous, new.revised_previous, new.first_actual, new.latest_actual) == (7, 8, 12, 16)
    assert (new.forecast, new.forecast_at_release, new.surprise) == (11, 9, 3)
    assert after.base.currency == early.quote.currency == "USD"
    assert not after.quote.releases and after.gate == "unknown"
    assert len(early.evidence.claims) == 3 and len(after.evidence.claims) == 6
    assert view(f, snapshot(cutoff=35)) == early


def test_no_backdating_or_surprise_from_late_forecast():
    f = Fixture()
    f.observe(batch(pos=1, ms=60, facts=(fact(pos=1, ms=60, published_ms=15, embargo_ms=85),)))
    f.observe(batch("consensus", pos=2, ms=70, facts=(fact("forecast", 2, 70, published_ms=10),)))
    assert not view(f, snapshot(cutoff=65)).quote.releases
    pending = view(f, snapshot(cutoff=80)).quote.releases[0]
    assert pending.first_actual is None and pending.surprise is None
    final = view(f, snapshot()).quote.releases[0]
    assert final.first_actual == 12 and final.surprise is None


def test_retraction_suppresses_citation_and_values():
    f = Fixture()
    f.observe(batch(ms=30, facts=(fact(),)))
    f.observe(
        batch(
            ms=40,
            pos=4,
            scan="new",
            facts=(fact(pos=4, ms=40, status="retracted", version="v2", previous="v1", value=None),),
        )
    )
    assert view(f, snapshot(position=3)).quote.releases[0].first_actual == 12
    current = view(f, snapshot())
    row = current.quote.releases[0]
    assert row.state == "withdrawn" and row.first_actual is None and not row.citations
    assert not current.evidence.claims


def test_competing_releases_widening_ask_and_stale_inverse_peer():
    f = Fixture()
    second = fact().event.model_copy(update={"series": "Employment"})
    f.observe(batch(ms=30, facts=(fact(), fact(item="jobs", event=second))))
    snap = snapshot()

    def tick(ms, ask):
        return Tick(at_ms=ms, available_ms=ms, committed=4, bid=100, ask=ask)

    quotes = Quotes(
        snapshot=snap,
        feed="archive",
        digits=5,
        before=tick(80, 102),
        after=tick(99, 106),
        peer="USDJPY",
        comparison=tick(50, 103),
        max_age_ms=10,
    )
    permission = grant(f, snap, quote_digest=digest(quotes.model_dump(mode="json")))
    result = project(f.book, snap, lambda _: permission, lambda: 120, quotes=quotes)
    assert len(result.quote.releases) == 2 and result.attribution == "unresolved"
    move = result.movement
    assert (move.bid_change, move.ask_change, move.spread_change) == (0, 4, 4)
    assert move.peer_state == "stale" and move.orientation == "INVERSE"
    with pytest.raises(PermissionError):
        project(f.book, snap, lambda _: permission, lambda: 120, quotes=quotes.model_copy(update={"feed": "other"}))


def test_authority_must_cover_cut_and_still_match_after_projection():
    f = Fixture()
    f.observe(batch(ms=30, facts=(fact(),)))
    snap = snapshot()
    live = grant(f, snap)
    for change in (
        {"expires_ms": 120},
        {"current_sources": frozenset()},
        {"historical_sources": frozenset()},
        {"enabled": False},
        {"snapshot": snapshot("USDEUR")},
        {"reconciled": False},
    ):
        with pytest.raises(PermissionError):
            view(f, snap, **change)
    for end in (
        None,
        live.model_copy(update={"current_sources": frozenset()}),
        live.model_copy(update={"native_base": "blocked"}),
    ):
        responses = iter((live, end))
        with pytest.raises(PermissionError):
            project(f.book, snap, lambda _, rows=responses: next(rows), lambda: 120)
    india = snap.model_copy(update={"scope": Scope(venue="NSE", subject="XYZ", horizon="swing", cutoff_ms=100)})
    with pytest.raises(PermissionError):
        project(f.book, india, lambda _: pytest.fail("foreign access"), lambda: 120)
