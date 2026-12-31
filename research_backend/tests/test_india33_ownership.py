"""Unfunded portfolio counterexamples and synthetic point-in-time peer tests."""

import json
from dataclasses import replace

import pytest

from research_backend.app.india33 import ownership as o
from research_backend.app.india33 import ownership_facts as facts
from research_backend.app.india33 import ownership_history as h


def test_vintage_scope_critical_fields_and_midrank():
    cohort = o.examples()
    firms = [f for f in cohort if f.kind == "operating" and f.sector == "Engineering"][:10]
    rows = facts.rank(firms, o.CUTOFF)
    assert len(rows) == 10 and all(r["score"] is not None for r in rows)
    assert rows == facts.rank(firms[::-1], o.CUTOFF)
    assert all(r["score"] is None for r in facts.rank(firms[:9], o.CUTOFF))
    tied = [replace(firms[0], key=f.key, issuer=f.issuer) for f in firms]
    assert all(r["score"] == 0.5 for r in facts.rank(tied, o.CUTOFF))
    first = firms[0]
    last = first.annual[-1]
    late = replace(last, published=o.CUTOFF, received=o.CUTOFF, revision=2, data={})
    assert facts.rank([replace(first, annual=first.annual + (late,)), *firms[1:]], o.CUTOFF) == rows
    with pytest.raises(ValueError):
        facts.rank([first, first], o.CUTOFF)
    for bad in (
        replace(last, scope="standalone"),
        replace(last, disputed=True),
        replace(last, data={}),
        replace(last, data={**last.data, "tax": 1.2}),
        replace(last, units="unknown"),
    ):
        invalid = replace(first, annual=(*first.annual[:-1], bad))
        assert all(r["score"] is None for r in facts.rank([invalid, *firms[1:]], o.CUTOFF))


def test_valuations_and_coverage():
    rows = o.demo()
    json.dumps(rows, allow_nan=False)
    assert sum(r["weight_bp"] for r in rows) == 1000
    assert any(r["score"] is None and r["weight_bp"] == 0 for r in rows)
    for kind in ("bank", "operating"):
        row = next(r for r in rows if r["kind"] == kind and r["score"] is not None)
        v = row["valuation"]
        assert v["bear"] < v["base"] < v["bull"]
        assert ("roa" in row["metrics"]) == (kind == "bank")
        assert ("roic" in row["metrics"]) == (kind == "operating")
    with pytest.raises(ValueError):
        facts.dcf(100, 0, 10, 0.05, 0.05, 0.15, 0.08)
    with pytest.raises(ValueError):
        facts.dcf(100, 0, 0, 0.1, 0.04, 0.15, 0.08)


def test_pending_turnover_and_veto():
    held = [o.Member(str(i), "A", 0.7, 500) for i in range(4)]
    add = o.Member("new", "A", 0.95, 0)
    assert o.targets([*held, add], 8000, 1000)["new"] == 0
    sold = replace(held[-1], held=300, score=0.2)
    # Confirmed 200 bp reduction. Proposed remaining sale cannot free capacity.
    assert o.targets([*held[:-1], sold, add], 8000, 1000, sold_bp=200)["new"] == 200
    pending = replace(add, pending=200)
    assert o.targets([pending], 10000, 300)["new"] == 300
    assert o.targets([add], 10000, None)["new"] == 0
    assert o.targets([add], 10000, 1000, bought_bp=500, sold_bp=500)["new"] == 0
    assert o.targets([replace(held[0], held=501), add], 9000, 1000)["new"] == 0
    assert o.targets([*held[:-1], replace(sold, score=None), add], 8000, 1000)["new"] == 0
    veto = replace(held[0], veto=True)
    report = o.rebalance([veto, add], 9000, 0)
    assert report["sales"] == {"0": 500} and report["breach"]
    assert report["weights"]["new"] == 0
    with pytest.raises(ValueError):
        o.targets([add, add], 10000, 1000)
    with pytest.raises(ValueError):
        o.targets([add], 10000, 1000, version=2, expected_version=1)


def test_preview_slots_cash_and_fees():
    old = [o.Member(str(i), str(i), 0.1, 100) for i in range(24)]
    new = o.Member("new", "N", 0.95, 0)
    assert o.targets([new, *old], 7600, 1000)["new"] == 0
    assert o.targets([new], 100, 1000, fee_bp=10)["new"] == 99
    assert o.share_budget(100000, 500, 6000, 0, 100000, occupied=False) == 0
    assert o.share_budget(100000, 500, 4900, 100, 100000, occupied=False) == 1
    assert o.share_budget(100000, 500, 4900, 100, 100000, occupied=True) == 0


def test_historical_records_and_reversed_distribution(tmp_path):
    path = tmp_path / "history.india33.sqlite"
    with h.History(path) as history:
        for i in range(30):
            history.position(f"lot{i}", f"I{i}", f"ISIN{i}", f"name{i}", 1, 5, 2)
        assert history.action("div", "ISIN0", 3, "dividend", 1, 40, 7) == 80
        assert history.action("div", "ISIN0", 3, "dividend", 1, 40, 7) == 0
        history.payment("receipt", "div", 80, 8)
        history.payment("receipt", "div", 80, 8)
    with h.History(path) as history:
        assert history.action("div", "ISIN0", 3, "dividend", 2, 30, 9) == -20
        assert history.reconcile(10, 1000, {})["nav"] == 980
        assert history.reconcile(8, 1000, {})["nav"] == 1000
        assert history.reconcile(10, 1000, {})["history"] == 30
        with pytest.raises(ValueError):
            history.action("div", "ISIN0", 3, "dividend", 2, 50, 9)
        with pytest.raises(ValueError):
            history.reconcile(4, 1000, {})
        with pytest.raises(ValueError):
            history.payment("receipt", "div", 100, 8)


def test_benchmark_external_flows_and_dates():
    # Each dated flow occurs after the valuation interval.
    marks = [h.Mark(1, 10000, 0, 0, 0, 100, 10000, 0), h.Mark(2, 12000, 1000, 10, 500, 110, 11900, 30)]
    result = h.compare(marks)
    assert result["net"] == pytest.approx(0.1)
    assert result["excess"] == pytest.approx(0)
    assert result["gross"] == pytest.approx(0.101)
    assert result["equal_weight"] == pytest.approx(0.09)
    for bad in (replace(marks[1], index=None), replace(marks[1], day=1), replace(marks[1], verified=False)):
        assert h.compare([marks[0], bad]) is None


def test_prior_revision_conflict_is_order_independent():
    from itertools import permutations

    companies = o.examples()[:10]
    first = companies[0]
    annual = first.annual[-1]
    for perm in permutations((annual, replace(annual, data={}), replace(annual, revision=2))):
        company = replace(first, annual=first.annual[:-1] + perm)
        result = facts.rank([company, *companies[1:]], o.CUTOFF)
        assert all(r["score"] is None for r in result)


@pytest.mark.parametrize("change", [dict(verified="false"), dict(veto=0), dict(verified=1)])
def test_rebalance_requires_boolean_approvals(change):
    with pytest.raises(ValueError):
        o.rebalance([o.Member("X", "Y", 1, 0, **change)], 10000, 1000)
    with pytest.raises(ValueError):
        o.rebalance([o.Member("X", "Y", 1, 0)], 10000, 1000, review="false")


@pytest.mark.parametrize("field", ["disputed", "comparable", "data"])
def test_duplicate_filings_cannot_hide_mistyped_evidence(field):
    companies = o.examples()[:10]
    first = companies[0]
    row = first.annual[-1]
    if field == "data":
        row = replace(row, data={**row.data, "tax": 0})
        bad = replace(row, data={**row.data, "tax": False})
    else:
        bad = replace(row, **{field: int(getattr(row, field))})
    for order in ((row, bad), (bad, row)):
        changed = replace(first, annual=first.annual[:-1] + order)
        assert all(r["score"] is None for r in facts.rank([changed, *companies[1:]], o.CUTOFF))


@pytest.mark.parametrize("field", ["verified", "invested", "index"])
def test_benchmark_flags_and_index_require_exact_types(field):
    start = h.Mark(1, 10000, 0, 0, 0, 100, 10000, 0, invested=True)
    finish = replace(start, day=2, **{field: True if field == "index" else "false"})
    assert h.compare([start, finish]) is None
