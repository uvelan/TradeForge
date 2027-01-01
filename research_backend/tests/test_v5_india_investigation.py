"""Real local catalogue, coordinator and role-scoped ownership notes on synthetic facts."""

import json

import pytest
from test_v5_india_collect import page, request
from test_v5_india_filings import doc
from test_v5_india_identity import listing, notice, snapshot
from test_v5_india_ownership import fixture

from research_backend.app.india_news.collect import collect
from research_backend.app.india_news.read import Window, project
from research_backend.app.investigations.india import Correction, SectorLead, investigate, three_horizons
from research_backend.app.ownership_views import panel
from research_backend.app.research_agent import Task
from research_backend.app.research_agent.india import IndiaCoordinator
from research_backend.app.research_agent.ledger import FixtureStore
from research_backend.app.research_tools import Request
from research_backend.app.research_tools.india import India, news


def model(_, raw):
    payload = json.loads(raw)
    if payload["phase"] == "planner":
        return b'{"request":["analyze_news"]}'
    return json.dumps(dict(conclusion="observe", facts=payload["facts"], contrary="recomputed")).encode()


def prepared(horizon, *, version=1, rows=None, copies=0, shares=0, target=500, offline_model=model, decision=None):
    snap = decision or snapshot(horizon=horizon, cutoff=99 + version)
    base = decision.scope.cutoff_ms if decision else 100
    now = base + 1
    rows = (notice(),) if rows is None else rows
    batches = []
    for i in range(copies + 1):
        source = f"copy{i}" if i else "nse"
        grant = request(source).grant.model_copy(update=dict(model=True, expires_ms=base + 50))
        req = request(source, grant=grant, end_ms=snap.scope.cutoff_ms)
        events = (
            tuple(n.model_copy(update=dict(source=source, receipt_position=3, committed=4)) for n in rows)
            if i
            else rows
        )
        batches.append(collect(req, (page(req, events, total=len(events), position=snap.position),), snap, now_ms=now))

    def authority():
        return snap, tuple(b.request.grant for b in batches), now

    args = tuple(batches), (listing(ends_ms=base + 1000),), Window(kind="control24", start_ms=0, expires_ms=base + 45)

    def current():
        return project(snap, *args, authority=authority, purpose="model")

    cut = current()
    ref = Request(snapshot=snap, tool="analyze_news", subject=snap.scope.subject, purpose="research", reference=snap.id)
    projected = news(ref, *args, authority=authority)
    cat = India(snap, (ref,), (projected,), lambda _: True, lambda: now)
    task = Task(
        snapshot=snap,
        portfolio="A",
        case="case-" + horizon,
        version=version,
        deadline=base + 40,
        model="fixture",
        references=(ref,),
    )
    agent = IndiaCoordinator(task, FixtureStore(), lambda _: True, lambda: now)
    agent.investigate(cat, offline_model)
    options = dict(current=current, now_ms=now)
    if horizon == "ownership":
        _, key, factor, thesis, inventory = fixture(shares, target=target)
        key = key.model_copy(update=dict(case_id=task.case, version=version))
        factor = factor.model_copy(update={"cutoff_ms": snap.scope.cutoff_ms})
        result = panel(cut, key, factor, thesis, inventory, (), now_ms=now)
        options["ownership"] = lambda: result
    return agent, cut, options


def run(horizon, documents=None, *, previous=None, prior=None, correction=None, **changes):
    agent, cut, options = prepared(horizon, **changes)
    return investigate(
        agent,
        cut,
        (doc(),) if documents is None else documents,
        previous=previous,
        prior=prior,
        correction=correction,
        **options,
    )


def test_syndication_and_separate_case_versions():
    notes = three_horizons(tuple(run(h, copies=20) for h in ("swing", "ownership", "intraday")))
    assert [n.disposition for n in notes] == ["watch", "wait", "unchanged"]
    for n in notes:
        assert n.filing.citations == ("ref",) and not n.filing.booked_revenue
        assert n.result.cause == "verified" and n.result.calls == 3 and n.allocation_paise == 0
    assert notes[-1].panel_vector and notes[-1].contrary
    with pytest.raises(ValueError):
        three_horizons(notes[:2] + notes[:1])


def test_mismatched_guidance_and_missing_proof():
    rows = (notice(item="guidance", citation="prior", published_ms=10), notice())
    prior = doc(item="guidance", citation="prior", value="-50000", unit="lakh")
    result = run("swing", previous=prior, rows=rows)
    assert result.guidance == "contradiction" and result.disposition == "review"
    assert run("swing", previous=prior.model_copy(update={"basis": "standalone"}), rows=rows).guidance == "incomparable"
    assert run("swing", rows=()).disposition == "abstain"
    assert run("swing", offline_model=None).disposition == "abstain"
    assert run("ownership", shares=1, target=0).queue == "review-required"


def test_linked_human_correction_and_stale_panel():
    first = run("ownership")
    correction = Correction(prior_sha256=first.fingerprint, reviewer="user", recorded_ms=100, reason="Check revision")
    newer = run("ownership", version=2, prior=first, correction=correction)
    assert newer.disposition == "review" and newer.correction == correction
    assert first.correction is None and newer.prior_sha256 == first.fingerprint
    with pytest.raises(PermissionError):
        run("ownership", prior=first, correction=correction)
    with pytest.raises(PermissionError):
        run("ownership", version=2, prior=first, correction=correction.model_copy(update={"reviewer": "other"}))
    agent, cut, options = prepared("ownership")
    outdated = options["ownership"]()
    options["ownership"] = lambda: outdated.model_copy(update={"vector": "stale"})
    with pytest.raises(PermissionError):
        investigate(agent, cut, (doc(),), **options)


def test_tcs_signed_basis_points_and_cost_denominator():
    lead = SectorLead(symbol="TCS", hundredths_bp=118, starting_paise=250000, round_trip_paise=268)
    text = lead.render()
    assert "led its sector by 1.18 basis points over 15 minutes" in text and "11% of estimated round-trip costs" in text
    lead.verify(text)
    for word, wrong in (
        ("led", "lagged"),
        ("basis points", "percent"),
        ("sector", "benchmark"),
        ("15", "5"),
        ("11%", "110%"),
    ):
        with pytest.raises(ValueError):
            lead.verify(text.replace(word, wrong))


def test_correction_keeps_the_original_period_and_receipt():
    first = run("ownership")
    revised = notice(
        version="v2",
        change="amended",
        predecessor="v1",
        citation="new",
        published_ms=101,
        received_ms=101,
        parsed_ms=101,
        committed_by_ms=101,
        receipt_position=60,
        committed=61,
    )
    released = doc(version="v2", citation="new", verified_ms=101, committed=61, stage="signed", signed=True)
    later = run("ownership", (released,), version=2, rows=(notice(), revised), prior=first)
    assert first.filing.citations == ("ref",) and first.filing.status == "unconfirmed"
    assert later.filing.status == "confirmed" and later.disposition == "review"
    assert later.prior_sha256 == first.fingerprint and later.filing.citations == ("new",)
    assert run("swing", previous=doc(item="absent")).disposition == "abstain"


def test_ownership_note_must_expire_with_the_underlying_panel():
    agent, cut, options = prepared("ownership")
    _, key, factor, thesis, inventory = fixture(expiry=102)
    key = key.model_copy(update={"case_id": agent.task.case})
    short = panel(cut, key, factor, thesis, inventory, (), now_ms=101)
    options["ownership"] = lambda: short
    assert investigate(agent, cut, (doc(),), **options).expires_ms == 102
    options["now_ms"] = 102
    with pytest.raises(PermissionError):
        investigate(agent, cut, (doc(),), **options)
