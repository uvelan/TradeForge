"""Offline transcript tests. Read the legacy identity constants without importing workers."""

import ast
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from research_backend.app.runtime_profiles import occurrences as occ


def ms(iso):
    return int(datetime.fromisoformat(iso).timestamp()) * 1000


DAY = ms("2026-03-06T00:00:00Z")
BASE = frozenset({"enabled", "reviewed", "owner_confirmed", "reconciled"})


class Fixture:
    def __init__(self):
        self.profile = uuid4()
        self.now = DAY + 3600000
        self.view = None
        self.journal = occ.Journal(lambda *_: self.view, lambda: self.now, self.profile, "a" * 64)

    def lease(self, job="BACKUP", venue="LOCAL", **changes):
        rule = occ.RULES[job, venue]
        defaults = dict(
            job=job,
            venue=venue,
            session="2026-03-06",
            phase=rule.phases[0] if rule.phases else "LIVE",
            partition=rule.partition,
            profile=self.profile,
            settings="c" * 64,
            destination="a" * 64 if job == "BACKUP" else None,
            saved_ms=DAY,
            due_ms=self.now,
            end_ms=DAY + 86400000,
        )
        return occ.Lease(
            slot=occ.Slot(**(defaults | changes)),
            generation=4,
            stop_revision=2,
            recovery_revision=3,
            rights_revision=2,
            token=uuid4(),
            attempt=1,
            claimed_ms=self.now,
            until_ms=self.now + 300000,
        )

    def observe(self, lease, outcome="claimed", proof=None, **changes):
        rule = occ.RULES[lease.slot.job, lease.slot.venue]
        values = dict(
            lease=lease, checks=BASE | rule.checks, stopped=False, quarantined=False, outcome=outcome, proof=proof
        )
        self.view = occ.Snapshot(**(values | changes))
        self.journal.observe(lease)


def test_reconcile_every_original_job_and_venue():
    path = Path(__file__).resolve().parents[1] / "app" / "job_ownership.py"
    constants = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in ast.parse(path.read_text("utf-8")).body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"JOBS", "INTERACTIVE", "LEASE_MS"}
    }
    assert len(occ.RULES) == 8 and constants["JOBS"].keys() == occ.RULES.keys()
    assert {name for (name, _), rule in occ.RULES.items() if not rule.phases} == constants["INTERACTIVE"]
    assert constants["LEASE_MS"] == 300000


@pytest.mark.parametrize("name", ["RECORD", "RECOVERY", "PAPER_START"])
def test_interactive_jobs_never_replay(name):
    f = Fixture()
    with pytest.raises(PermissionError):
        f.observe(f.lease(name, "FX"))


def test_single_incumbent_backup_even_when_partition_target_generation_or_settings_change():
    f = Fixture()
    for change in (
        dict(partition="INDIA"),
        dict(partition="FX"),
        dict(profile=uuid4()),
        dict(destination="b" * 64),
        dict(destination=None),
        dict(saved_ms=f.now + 1),
        dict(session="2026-03-05"),
        dict(due_ms=DAY - 1),
    ):
        with pytest.raises(PermissionError):
            f.observe(f.lease(**change))
    original = f.lease()
    f.observe(original)
    with pytest.raises(PermissionError):
        f.journal.observe(original)
    f.observe(original, "published", "1" * 64)
    with pytest.raises(PermissionError):
        f.observe(original, "published", "1" * 64)
    with pytest.raises(PermissionError):
        f.observe(f.lease(settings="b" * 64).model_copy(update={"generation": 5}))
    assert len(f.journal.transcript) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"generation": 5},
        {"stop_revision": 3},
        {"recovery_revision": 4},
        {"rights_revision": 3},
        {"token": uuid4()},
        {"attempt": 2},
    ],
)
def test_old_callback_cannot_publish_even_after_an_observed_head_rolls_back(change):
    f = Fixture()
    old = f.lease()
    f.observe(old)
    f.view = f.view.model_copy(update={"lease": old.model_copy(update=change)})
    with pytest.raises(PermissionError):
        f.journal.observe(old)
    with pytest.raises(PermissionError):
        f.observe(old, "published", "2" * 64)
    assert len(f.journal.transcript) == 1


@pytest.mark.parametrize("failure", ["stopped", "quarantined", "missing", "expired", "settings", "target-down"])
def test_no_revival_or_failover_of_unresolved_work(failure):
    f = Fixture()
    old = f.lease()
    f.observe(old)
    if failure == "missing":
        f.view = None
    elif failure == "expired":
        f.now = old.until_ms
    elif failure == "settings":
        f.view = f.view.model_copy(update={"lease": f.lease(settings="e" * 64)})
    elif failure == "target-down":
        f.view = f.view.model_copy(update={"checks": BASE})
    else:
        f.view = f.view.model_copy(update={failure: True})
    with pytest.raises(PermissionError):
        f.journal.observe(old)
    f.now = old.claimed_ms
    with pytest.raises(PermissionError):
        f.observe(old, "published", "2" * 64)
    with pytest.raises(PermissionError):
        f.observe(f.lease())
    assert len(f.journal.transcript) == 1


def test_stop_across_jobs_and_clean_peer_isolation():
    f = Fixture()
    with pytest.raises(PermissionError):
        f.observe(f.lease("ROUTINE", "NSE"), stopped=True)
    with pytest.raises(PermissionError):
        f.observe(f.lease("ROUTINE", "BSE"))
    f.observe(f.lease("RETENTION", "FX", profile=uuid4()))


def test_fresh_retry_only_after_confirmed_no_effect_and_delay():
    f = Fixture()
    old = f.lease()
    f.observe(old)
    with pytest.raises(PermissionError):
        f.observe(old, "confirmed_no_effect")
    f.observe(old, "confirmed_no_effect", "1" * 64)

    def retry():
        return old.model_copy(update=dict(attempt=2, token=uuid4(), claimed_ms=f.now, until_ms=f.now + 300000))

    f.now += 299999
    with pytest.raises(PermissionError):
        f.observe(retry())
    f.now += 1
    current = retry()
    f.observe(current)
    with pytest.raises(PermissionError):
        f.journal.observe(old)
    f.observe(current, "published", "2" * 64)
    assert len(f.journal.transcript) == 4


def test_local_routines_are_independent_and_windows_expire():
    f = Fixture()
    for venue in ("NSE", "BSE"):
        lease = f.lease("ROUTINE", venue, end_ms=f.now + 60000)
        with pytest.raises(PermissionError):
            f.observe(lease, checks=BASE)
        f.observe(lease)
        f.now += 60000
        with pytest.raises(PermissionError):
            f.observe(lease, "published", "1" * 64)
    assert len(f.journal.transcript) == 2


def test_only_latest_completed_weekday_midnight_summary_across_dst():
    f = Fixture()
    start = ms("2026-03-06T10:05:00Z")
    end = ms("2026-03-09T09:05:00Z")
    f.now = end - 1
    good = f.lease("MIDNIGHT", "FX", due_ms=start, end_ms=end)
    with pytest.raises(PermissionError):
        f.observe(f.lease("MIDNIGHT", "FX", due_ms=start, end_ms=end + 3600000))
    f.observe(good)
    f.now = end
    with pytest.raises(PermissionError):
        f.observe(good, "published", "1" * 64)


def test_strict_fields_even_on_copied_models_and_no_missing_history():
    f = Fixture()
    with pytest.raises(ValidationError):
        f.journal.observe(f.lease().model_copy(update={"attempt": True}))
    with pytest.raises(PermissionError):
        f.observe(f.lease().model_copy(update={"attempt": 2}))
    with pytest.raises(PermissionError):
        f.observe(f.lease(), "published", "1" * 64)


@pytest.mark.parametrize("failure", ["wrong", "malformed", "unavailable"])
def test_authority_failure_permanently_fences_callback(failure, monkeypatch):
    f = Fixture()
    old = f.lease()
    f.observe(old)

    def read(*_):
        if failure == "wrong":
            return f.view.model_copy(update={"lease": f.lease("RETENTION", "FX")})
        if failure == "malformed":
            return f.view.model_copy(update={"stopped": 1})
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(f.journal, "_read", read)
        with pytest.raises(PermissionError):
            f.journal.observe(old)
    with pytest.raises(PermissionError):
        f.observe(old, "published", "2" * 64)
