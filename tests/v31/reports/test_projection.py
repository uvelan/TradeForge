"""Only constructed C1 summaries and synthetic incident evidence."""
import json
from dataclasses import FrozenInstanceError, replace

import pytest

from research_backend.app.replay.coverage._bundle import BOOKS
from research_backend.app.replay.receipts import _totals
from research_backend.app.replay.reports import Health, Pool, Research, Surveillance, _digest, project, synthetic
from research_backend.app.replay.reports._examples import NAMES, PARENTS, Balance
from research_backend.app.replay.reports.incident import drill


def archive():
    names, accounts, decisions = [], [], []
    for book in BOOKS:
        family, arm = book.split()
        names.append(dict(source_family=family, legacy_id=arm, display_name=NAMES[arm]))
        accounts.append(dict(family=family, legacy_id=arm, fills=0, closed=0, net_cents=0,
                             open=0, pending=0, unsettled=0))
        for key in PARENTS:
            decisions.append(dict(book=book, parent=key, review="control" if arm == "A" else "pass",
                                  delivery="not_required" if arm == "A" else "unknown",
                                  completion_from_close_ms=None if arm == "A" else 100,
                                  reservation="none", hypothetical_return=None))
    pins = {"Original": "a"*64, "V3": "b"*64}
    parents = [dict(parent=p, close_ms=60000*i, facts_equal=True, seq_equal=True) for i, p in enumerate(PARENTS)]
    coverage = dict(parents=parents, roles=names, hashes=pins, decisions=decisions,
                    totals=dict(parents=len(parents), decisions=len(decisions), reservations=0))
    coverage["digest"] = _digest(coverage)
    ledger = dict(books=accounts, reservations=[], totals=_totals(accounts, []))
    return dict(version=1, mode="observed", coverage=coverage, ledger=ledger, provenance=pins,
                limitations=dict(expected_active_boundaries=None, valid_assessments=None, formation_coverage=None))


def test_archived_unknown_is_never_a_synthetic_fallback():
    source = archive()
    source["private"] = "confidential-string"
    report = project(source)
    assert report["mode"] == "observed" and report["as_of_ms"] is None
    assert "confidential-string" not in json.dumps(report)
    assert report["coverage"] == dict(reviewed=7, decisions=126, expected=None, assessed=None)
    assert [e["parent"] for e in report["examples"]] == list(PARENTS)
    assert all(len(e["rows"]) == 7 for e in report["examples"])
    rows = [r for e in report["examples"] for r in e["rows"]]
    assert len({r["receipt"] for r in rows}) == len(rows)
    assert all(r["net_cents"] is r["model"] is r["visible_ms"] is r["run"] is r["policy"] is None for r in rows)
    assert all(p["open"] is None and p["entry"] == "unknown" for p in report["pools"])
    assert report["settlement"]["open"] == 0 and report["deadline"]["open"] is None
    assert report["health"]["observer_age_ms"] is None and report["research"]["eligible"] is None
    assert [len(w["books"]) for w in report["windows"]] == [6, 12]
    assert all(w["slots"] is w["stop_ms"] is w["feed_missing"] is None for w in report["windows"])
    assert report == project(source)


@pytest.mark.parametrize("damage", [
    lambda data: data["coverage"]["decisions"].pop(),
    lambda data: data["coverage"]["roles"][0].update(display_name="confidential-string"),
    lambda data: data["coverage"]["decisions"][0].update(delivery="visible"),
    lambda data: data["coverage"]["parents"][1].update(close_ms=True),
    lambda data: data["ledger"]["books"][0].update(open=1),
    lambda data: data["ledger"]["books"][1].update(net_cents=-20),
    lambda data: data["ledger"]["books"].append(data["ledger"]["books"][0]),
    lambda data: data["limitations"].update(formation_coverage=1),
])
def test_unsafe_joins_even_with_recomputed_projection_digest(damage):
    report = archive()
    damage(report)
    coverage = report["coverage"]
    coverage["digest"] = _digest({k: v for k, v in coverage.items() if k != "digest"})
    with pytest.raises(ValueError, match="^operator evidence unavailable$"):
        project(report)


def test_unverified_source_or_surveillance_does_not_grant_health():
    with pytest.raises(ValueError):
        project(archive(), sources={"V3": b"confidential-string"})
    with pytest.raises(ValueError):
        project(archive(), surveillance={"pools": []})
    with pytest.raises(ValueError):
        Research(eligible=True)
    with pytest.raises(ValueError):
        Health(projection_stale=False)
    expired = Pool("V3", reduction="expired", entry="enabled")
    with pytest.raises(ValueError):
        project(archive(), surveillance=Surveillance(100, (Pool("Original"), expired)))
    stale = Surveillance(10_000, health=Health(observer_age_ms=5000, projection_stale=True, last_verified_ms=2000))
    assert project(archive(), surveillance=stale)["health"]["last_verified_ms"] == 2000
    with pytest.raises(ValueError):
        project(archive(), surveillance=replace(stale, as_of_ms=1000))


def test_independent_late_receipt_and_expired_reduction():
    report = synthetic()
    assert report["mode"] == "synthetic" and report["pools"][1]["reduction"] == "expired"
    flat, unpriced = report["pools"]
    assert flat["open"] == flat["pending"] == flat["unsettled"] == flat["risk_cents"] == 0
    assert unpriced["unpriced"] and unpriced["risk_cents"] is None
    assert report["health"]["service_age_ms"] < 5000 <= report["health"]["recorder_age_ms"]
    assert report["health"]["observer_age_ms"] >= 5000 and report["health"]["projection_stale"]
    assert len(report["windows"]) == 2
    deadline, final = Balance(**report["deadline"]), Balance(**report["settlement"])
    pin = _digest(report["deadline"])
    recovery, = [r for e in report["examples"] for r in e["rows"] if r["outcome"] == "recovery"]
    assert deadline.recover(final.at_ms, recovery["receipt"]) == final
    assert final.recovered == deadline.recovered+1 and final.open == deadline.open-1
    assert deadline.digest != final.digest and _digest(report["deadline"]) == pin
    with pytest.raises(FrozenInstanceError):
        deadline.open = 0
    with pytest.raises(ValueError):
        deadline.recover(deadline.at_ms, recovery["receipt"])


def test_real_observer_cadence_durable_incident_and_independent_stale_writer(tmp_path):
    path = tmp_path / "incident"
    result = drill(path)
    assert result.fresh_allowed and result.heartbeat_age_ms >= 5000
    assert result.observer_stopped and result.writer_fenced
    assert 950 <= result.cadence_ms < 2500 and 0 <= result.incident_ms <= 5000
    assert json.loads(path.read_bytes())["event"] == "FEED_LOST"
