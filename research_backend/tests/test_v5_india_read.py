import pytest
from test_v5_india_collect import page, request
from test_v5_india_identity import listing, notice, snapshot

from research_backend.app.india_news.collect import collect
from research_backend.app.india_news.read import Window, project
from research_backend.app.india_workspace import Session


def view(
    records, *, snap=None, window=None, calendar=(), archive=False, purpose="display", authority=None, grants=None
):
    snap = snap or snapshot()
    at = snap.scope.cutoff_ms
    window = window or Window(kind="control24", start_ms=max(0, at - 86400000), expires_ms=at + 50)
    req = request(end_ms=at, archive=archive)
    grant = req.grant.model_copy(update={"expires_ms": at + 50, "model": True})
    req = req.model_copy(update={"grant": grant})
    batch = collect(req, (page(req, records, total=len(records), position=snap.position),), snap, now_ms=at)
    names = (
        listing(ends_ms=at + 5),
        listing(issuer="other", exchange_id="other", isin="other", symbol="OTHER", ends_ms=at + 5),
    )
    return project(
        snap,
        (batch,),
        names,
        window,
        authority=authority or (lambda: (snap, grants or (grant,), at)),
        purpose=purpose,
        calendar=calendar,
    )


def test_513_unrelated_never_displace_a_scoped_claim():
    target = notice()
    noise = tuple(notice(exchange_id="other", item=f"unrelated{i}", published_ms=30) for i in range(513))
    control = view((target,), purpose="model")
    assert view(noise + (target,), purpose="model") == control
    assert len(control.evidence.claims) == 1 and control.evidence.claims[0].id == "report"
    assert view((notice(exchange_id=None),)).unresolved == 1
    assert not view((notice(exchange_id=None),)).general
    assert view((notice(exchange_id=None, kind="general"),)).general[0].id == "report"


def test_friday_holiday_correction_and_original_cut():
    day = 86400000
    monday = snapshot(day * 3)
    friday = notice(published_ms=200)
    calendar = (
        Session(venue="NSE", source="calendar", known_ms=1, committed=1, close_ms=100, trading=True),
        Session(venue="NSE", source="calendar", known_ms=1, committed=2, close_ms=day * 2, trading=False),
    )
    window = Window(kind="since-close", start_ms=100, expires_ms=day * 3 + 50)
    assert not view((friday,), snap=monday).evidence.claims
    old = view((friday,), snap=monday, calendar=calendar, window=window)
    assert old.evidence.claims[0].version == "v1"
    later = notice(
        published_ms=day * 3 + 1,
        received_ms=day * 3 + 2,
        parsed_ms=day * 3 + 3,
        committed_by_ms=day * 3 + 4,
        version="v2",
        predecessor="v1",
        change="amended",
        receipt_position=40,
        committed=41,
    )
    new = view((friday, later), snap=snapshot(day * 3 + 5), calendar=calendar, window=window)
    assert len(new.history) == 2 and new.evidence.claims[0].version == "v2" and old.evidence.claims[0].version == "v1"
    with pytest.raises(ValueError):
        view((friday,), snap=monday, window=window)


def test_coverage_history_omissions_and_precision():
    all_rows = tuple(notice(item=f"story{i}", published_ms=20 + i) for i in range(6))
    result = view(all_rows)
    assert len(result.display) == 5 and result.omitted == 1 and result.evidence.claims[-1].id == "story0"
    original = notice()
    deleted = notice(change="retracted", predecessor="v1", version="v2")
    retracted = view((deleted, original))
    assert retracted.retractions == 1 and not retracted.evidence.claims
    assert view((notice(archival=True),), archive=True).evidence.coverage[0].state == "archive_only"
    assert not view((notice(archival=True),), archive=True).evidence.claims
    assert not view((notice(embargo_ms=101),)).evidence.claims
    assert not view((notice(published_ms=100, precision_ms=2),)).evidence.claims
    assert view((notice(embargo_ms=99, uncertainty_ms=1),)).evidence.claims[0].latest_ms == 100


def test_revoked_during_use_and_late_grant_are_denied():
    snap = snapshot()
    allowed = request().grant.model_copy(update={"model": True})
    for change in (dict(display=False), dict(epoch=2), dict(expires_ms=100), dict(enabled=False), dict(model=False)):
        calls = iter(((snap, (allowed,), 100), (snap, (allowed.model_copy(update=change),), 100)))
        with pytest.raises(PermissionError):
            view((notice(),), purpose="model", authority=calls.__next__)


def test_other_issuer_retraction_and_conflict_do_not_change_subject():
    target = notice()
    retraction = notice(item="different", exchange_id="other", version="v2", predecessor="v1", change="retracted")
    gap = notice(item="another", exchange_id="other", version="v2", predecessor="v1", change="amended")
    assert view((target, retraction, gap)) == view((target,))
    with pytest.raises(PermissionError):
        view((target,), purpose="other")


def test_projection_preserves_earliest_source_grant_deadline():
    snap = snapshot(horizon="ownership")
    grant = request().grant.model_copy(update={"expires_ms": 102})
    req = request(grant=grant)
    batch = collect(req, (page(req, (notice(),), position=snap.position),), snap, now_ms=101)
    window = Window(kind="control24", start_ms=0, expires_ms=145)
    result = project(snap, (batch,), (listing(),), window, authority=lambda: (snap, (grant,), 101), purpose="display")
    assert result.window.expires_ms == 102 and result.evidence.snapshot == snap


@pytest.mark.parametrize("channel", ["issuer", "Upstox"])
def test_empty_batch_cannot_be_reused_for_another_subject(channel):
    original = snapshot()
    foreign = original.model_copy(update=dict(scope=original.scope.model_copy(update={"subject": "other"})))
    req = request(channel, channel)
    batch = collect(req, (page(req, (), total=0),), original, now_ms=101)
    window = Window(kind="control24", start_ms=0, expires_ms=145)
    with pytest.raises(ValueError, match="No target key"):
        project(foreign, (batch,), (), window, authority=lambda: (foreign, (req.grant,), 101), purpose="display")
