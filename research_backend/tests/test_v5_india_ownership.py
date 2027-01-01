from dataclasses import replace

import pytest
from test_v5_india_identity import notice, snapshot
from test_v5_india_read import view

from research_backend.app.contracts_v2 import CaseKey
from research_backend.app.india33.ownership import CUTOFF, examples
from research_backend.app.ownership_views import Factor, Inventory, Journal, Selection, Thesis, factors, panel
from research_backend.app.policy_bounds.india import Holding


def fixture(shares=0, *, target=500, price=100, broken=False, expiry=200, basis=100, eligible=None, missing=False):
    cut = view((notice(),), snap=snapshot(horizon="ownership"))
    key = CaseKey(case_id="case", portfolio="A", version=1, review_version=0)
    factor = Factor(issuer="issuer", cutoff_ms=100, quality=0.9, value=0.9, score=0.9, reason="Eligible", veto=False)
    thesis = Thesis(
        issuer="issuer",
        summary="Recurring revenue",
        contrary="Margin pressure",
        indicators=("debt", "margin", "cash-flow"),
        low_paise=100,
        high_paise=160,
        known_ms=90,
        expires_ms=expiry,
        next_review_ms=200,
        invalidation="Debt covenant breach",
        governance="clear",
        broken=broken,
    )
    held = Holding(
        as_of_ms=99,
        expires_ms=170,
        shares=shares,
        settled=shares,
        pledged=0,
        eligible=shares if eligible is None else eligible,
        lot=1,
        price_paise=price,
        target_paise=target,
        fees_paise=2,
    )
    stock = Inventory(
        portfolio="A", issuer="issuer", isin="IN1", venues=("NSE", "BSE"), holding=held, cost_basis_paise=basis
    )
    return cut, key, factor, thesis, None if missing else stock


@pytest.mark.parametrize(
    "queue,options,quantity",
    [
        ("research", dict(price=120), 0),
        ("buy", {}, 0),
        ("add", dict(shares=1), 0),
        ("hold", dict(shares=2, price=120), 0),
        ("partial-sell", dict(shares=5, target=210), 2),
        ("sell", dict(shares=2, broken=True), 2),
        ("review-required", dict(shares=1, target=0), 0),
        ("review-required", dict(shares=1, basis=None), 0),
        ("review-required", dict(expiry=101), 0),
        ("review-required", dict(missing=True), 0),
        ("sell", dict(shares=3, eligible=0, broken=True), 0),
    ],
)
def test_queues_and_no_double_counting(queue, options, quantity):
    result = panel(*fixture(**options), (), now_ms=101)
    assert result.queue == queue and result.case.decision == queue
    assert result.review_quantity == quantity and result.allocation_paise == 0
    assert result.shares == (None if options.get("missing") else options.get("shares", 0))
    assert result.urgent is bool(options.get("broken"))
    assert result.factor.reason != result.thesis.summary


def test_ev4_scope_generation_history_and_fingerprint():
    cut, key, factor, thesis, stock = fixture(1)
    base = panel(cut, key, factor, thesis, stock, (), now_ms=101)
    active = Selection(generation=3, snapshot=cut.evidence.snapshot, key=key)
    assert active.accepts(3, base, now_ms=101) and not active.accepts(1, base, now_ms=101)
    changed = panel(cut, key, factor, thesis.model_copy(update=dict(summary="Revised")), stock, (), now_ms=101)
    assert changed.vector != base.vector
    journal = Journal(
        portfolio="A", case_id="case", version=1, review_version=1, actor="reviewer", decision="defer", recorded_ms=101
    )
    new = panel(cut, key.model_copy(update=dict(review_version=1)), factor, thesis, stock, (journal,), now_ms=102)
    assert new.vector == base.vector and not active.accepts(3, new, now_ms=102)
    with pytest.raises(ValueError):
        panel(cut, key, factor, thesis, stock, (journal,), now_ms=102)
    with pytest.raises(ValueError):
        panel(cut, key.model_copy(update=dict(portfolio="B")), factor, thesis, stock, (), now_ms=101)


def test_original_quality_and_valuation_ranks():
    firms = tuple(replace(f, issuer=f"company-{i}") for i, f in enumerate(examples()))
    rows = factors(firms, CUTOFF)
    assert {r.issuer for r in rows} == {f.issuer for f in firms}
    assert {r.issuer for r in rows}.isdisjoint(f.key for f in firms)
    assert any(r.score is not None and r.score == (r.quality + r.value) / 2 for r in rows)
    with pytest.raises(ValueError):
        factors(firms + firms, CUTOFF)


@pytest.mark.parametrize("deadline", ["valuation", "holding", "review", "window"])
def test_earliest_deadline_blocks_stale_buy_and_requires_review(deadline):
    current, key, factor, thesis, inventory = fixture(expiry=102 if deadline == "valuation" else 200)
    if deadline == "holding":
        inventory = inventory.model_copy(update=dict(holding=inventory.holding.model_copy(update={"expires_ms": 102})))
    if deadline == "review":
        thesis = thesis.model_copy(update={"next_review_ms": 102})
    if deadline == "window":
        current = current.model_copy(update=dict(window=current.window.model_copy(update={"expires_ms": 102})))
    args = current, key, factor, thesis, inventory, ()
    first = panel(*args, now_ms=101)
    assert first.queue == "buy" and first.case.snapshot.expires_ms == 102
    active = Selection(generation=1, snapshot=current.evidence.snapshot, key=key)
    assert active.accepts(1, first, now_ms=101)
    assert not active.accepts(1, first, now_ms=102)
    if deadline == "window":
        with pytest.raises(PermissionError):
            panel(*args, now_ms=102)
    else:
        stale = panel(*args, now_ms=102)
        assert stale.queue == "review-required" and stale.case.snapshot.expires_ms == 150
        assert first.vector != stale.vector and active.accepts(1, stale, now_ms=102)
