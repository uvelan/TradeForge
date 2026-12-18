"""No network, live terminal or mutable broker profile needed."""
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
import sqlite3

import numpy as np
import pytest

from research_backend.app.midnight_market import NY, stamp
from research_backend.app.midnight_continuation import Observation
from scripts import midnight_daily as daily
from scripts import midnight_rejection_audit as audit
from scripts.midnight_research_cache import AuditCache, atomic_write

DAY = date(2026, 12, 17)


def test_cache_revision_corruption_and_chained_receipts(tmp_path):
    c = AuditCache(tmp_path, "revision")
    key = c.key("forward", "broker", ["receipt"])
    c.put(key, dict(touch=False))
    assert c.get(key) == {"touch": False}
    assert c.get(c.key("forward", "broker", ["changed"])) is None
    assert c.get(c.key("forward", "peer", ["receipt"])) is None
    assert AuditCache(tmp_path, "changed").key("forward", "broker", ["receipt"]) != key
    with sqlite3.connect(c.path) as conn:
        conn.execute("UPDATE entries SET payload=?", (b"damaged",))
    assert c.get(key) is None
    c.put(key, {"recovered": True})
    assert c.get(key)["recovered"]


def test_report_replacement_keeps_last_good_result(tmp_path):
    dest = tmp_path / "results.json"
    atomic_write(dest, dict(safe=True))
    with pytest.raises(ValueError):
        atomic_write(dest, dict(invalid=float("nan")))
    assert json.loads(dest.read_bytes()) == {"safe": True}
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.parametrize("day", [DAY, date(2026, 7, 10)])
def test_due_time_respects_dst_and_weekend(day):
    def ny(d, minute):
        return datetime(d.year, d.month, d.day, 5, minute, tzinfo=NY).astimezone(UTC)
    assert daily.last_due(ny(day, 4)) == day - timedelta(days=1)
    assert daily.last_due(ny(day, 5)) == day
    friday = date(2026, 7, 10)
    assert daily.last_due(ny(friday + timedelta(days=3), 4)) == friday


def test_offline_and_not_due_never_download(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "next_day", lambda *args: (DAY, "hash"))
    monkeypatch.setattr(daily, "capture_one", lambda *args: pytest.fail("unexpected download"))
    for enabled, through in [(False, DAY), (True, DAY - timedelta(days=1))]:
        daily.collect(tmp_path, {}, through, {}, 0, enabled)


def test_provider_failure_does_not_skip_or_block_other_feeds(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "next_day", lambda *args: (DAY, "hash"))
    called = []
    def capture(root, study, broker, day):
        called.append((broker, day))
        if broker == "exness":
            raise ConnectionError("secret URL")
    monkeypatch.setattr(daily, "capture_one", capture)
    status = daily.collect(tmp_path, {}, DAY + timedelta(days=1), {}, 10, True)
    assert called == [(b, DAY) for b in daily.FEEDS]
    assert "secret" not in json.dumps(status)
    assert status["exness"]["state"] == "pending" and status["dukascopy"]["state"] == "captured"
    called.clear()
    daily.collect(tmp_path, {}, DAY, status, 11, True)
    assert ("exness", DAY) not in called
    daily.collect(tmp_path, {}, DAY, status, 911, True)
    assert called.count(("exness", DAY)) == 1


@pytest.fixture
def local_database(tmp_path, monkeypatch):
    from research_backend.app import db
    monkeypatch.setattr(db, "DATABASE", tmp_path / "tradeforge.sqlite3")
    db.initialize()


@pytest.fixture
def daily_study(tmp_path, monkeypatch, local_database):
    monkeypatch.setattr(daily, "study_root", lambda: tmp_path)
    monkeypatch.setattr(daily, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(daily, "checked", lambda *args: dict(first_session=str(DAY), sources=[{}]))
    monkeypatch.setattr(daily, "identity", lambda *args: {})
    monkeypatch.setattr(daily, "inputs", lambda: [tmp_path])
    monkeypatch.setattr(daily, "next_day", lambda *args: (DAY, "hash"))
    monkeypatch.setattr(daily, "last_due", lambda now: DAY)
    atomic_write(tmp_path / "registration.json", {})
    atomic_write(tmp_path / "paper/registration.json", dict(registered="test"))
    return tmp_path / "reports/daily.json"


def test_bad_registration_replaces_stale_success_status(daily_study, monkeypatch):
    atomic_write(daily_study, dict(state="current", report="old"))
    def fail(*args):
        raise ValueError("private registration detail")
    monkeypatch.setattr(daily, "checked", fail)
    with pytest.raises(ValueError):
        daily.cycle()
    status = json.loads(daily_study.read_bytes())
    assert status["state"] == "failed" and status["error"] == "ValueError"
    assert "report" not in status and "private" not in str(status)


def test_corrupt_capture_fails_closed_without_publishing(daily_study, monkeypatch):
    def invalid(*args):
        raise ValueError("Changed tick archive")
    monkeypatch.setattr(daily, "capture_one", invalid)
    monkeypatch.setattr(daily, "process", lambda *args: pytest.fail("published after integrity error"))
    status = daily.cycle(capture=True)
    assert status["state"] == "verification_failed"
    assert all(r["state"] == "verification_failed" for r in status["feeds"].values())
    assert "report" not in status and json.loads(daily_study.read_bytes()) == status


def test_damaged_retained_bundle_is_not_a_publication_delay(daily_study, monkeypatch):
    root = daily.study_root()
    (root / "captures" / "exness" / f"daily-{DAY}" / "ticks").mkdir(parents=True)
    def corrupt(*args):
        raise ValueError("Missing current session")
    monkeypatch.setattr(daily, "check_capture", corrupt)
    with pytest.raises(ValueError, match="Invalid retained capture") as exc:
        daily.capture_one(root, {}, "exness", DAY)
    assert not daily.provider_delay(exc.value)


def test_offline_check_cannot_reset_provider_backoff(daily_study, monkeypatch):
    calls = []
    def delayed(*args):
        calls.append(args[2])
        raise ValueError("Dukascopy mirror has not published this month")
    monkeypatch.setattr(daily, "capture_one", delayed)
    monkeypatch.setattr(daily, "process", lambda *args: {})
    monkeypatch.setattr(daily, "audit", lambda *args, **kwargs: dict(observations=0, unavailable=["missing"]))
    first = daily.cycle(capture=True)
    assert first["state"] == "pending"
    daily.cycle(capture=False)
    assert daily.cycle(capture=True)["feeds"] == first["feeds"]
    assert calls == list(daily.FEEDS)


def test_stop_during_audit_preserves_last_report(daily_study, monkeypatch):
    monkeypatch.setattr(daily, "process", lambda *args: {})
    report = daily.REPORTS / f"{DAY}.reach.json"
    atomic_write(report, {"before": True})
    def stop_during_replay(*args, **kwargs):
        atomic_write(daily.study_root() / "paper/STOP.json", {})
        return dict(observations=0, unavailable=[])
    monkeypatch.setattr(daily, "audit", stop_during_replay)
    assert daily.cycle()["state"] == "stopped"
    assert json.loads(report.read_bytes()) == {"before": True}


def test_partial_download_is_discarded_and_completed_archive_is_reused(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "last_due", lambda *args: DAY)
    monkeypatch.setattr(daily, "check_capture", lambda path, *args: (path / "manifest.json").read_bytes())
    upcoming = [DAY]
    monkeypatch.setattr(daily, "next_day", lambda *args: (upcoming[0], "hash"))
    calls = []
    def download(broker, day, folder):
        path = folder / "ticks"
        path.mkdir(parents=True)
        calls.append(day)
        if len(calls) == 1:
            raise OSError("interrupted")
        (path / "manifest.json").write_text("{}")
        return path
    monkeypatch.setattr(daily, "acquire", download)
    def run():
        daily.capture_one(tmp_path, {}, "exness", DAY)
    with pytest.raises(OSError):
        run()
    assert not list(tmp_path.glob("pending-*"))
    monkeypatch.setattr(daily, "evaluate", lambda *args: (_ for _ in ()).throw(ValueError("unavailable")))
    with pytest.raises(ValueError, match="unavailable"):
        run()
    monkeypatch.setattr(daily, "evaluate", lambda *args: upcoming.__setitem__(0, DAY + timedelta(days=1)))
    run()
    assert calls == [DAY, DAY]
    with pytest.raises(ValueError, match="already recorded"):
        run()


def test_capture_checks_both_pairs_and_session_end(tmp_path, monkeypatch):
    parts = []
    for symbol in daily.PAIRS:
        d = DAY
        while d >= DAY - timedelta(days=31):
            parts.append(dict(symbol=symbol, day=str(d)))
            d -= timedelta(days=1)
    manifest = dict(partitions=parts, basis="bid/ask integer 1e-5")
    atomic_write(tmp_path / "manifest.json", manifest)
    monkeypatch.setattr(daily, "comparison_feed", lambda a: daily.FEEDS["exness"])
    def quotes(folder, part):
        late = part["symbol"] == daily.PAIRS[-1]
        d = date.fromisoformat(part["day"])
        return np.array([[stamp(d)*1000, 1, 2], [(stamp(d, 5) + (0 if late else 60))*1000, 1, 2]])
    monkeypatch.setattr(daily, "read_quotes", quotes)
    with pytest.raises(ValueError, match="not published"):
        daily.check_capture(tmp_path, "exness", DAY)
    monkeypatch.setattr(daily, "read_quotes", lambda *args: np.array([[1, 1, 2], [stamp(DAY, 5)*1000, 1, 2]]))
    with pytest.raises(ValueError, match="Wrong UTC partition"):
        daily.check_capture(tmp_path, "exness", DAY)
    manifest["partitions"].append(parts[0])
    atomic_write(tmp_path / "manifest.json", manifest)
    with pytest.raises(ValueError, match="Duplicate"):
        daily.check_capture(tmp_path, "exness", DAY)


def test_stop_prevents_download_scoring_and_publication(tmp_path, monkeypatch, local_database):
    monkeypatch.setattr(daily, "study_root", lambda: tmp_path)
    monkeypatch.setattr(daily, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(daily, "checked", lambda *args: {})
    monkeypatch.setattr(daily, "identity", lambda *args: {})
    atomic_write(tmp_path / "registration.json", {})
    atomic_write(tmp_path / "paper/registration.json", dict(registered="test"))
    atomic_write(tmp_path / "paper/STOP.json", {})
    monkeypatch.setattr(daily, "collect", lambda *args: pytest.fail("stop bypassed"))
    assert daily.cycle(capture=True)["state"] == "stopped"


def test_cached_history_still_verifies_source_bytes(tmp_path, monkeypatch):
    broker = "exness"
    root = tmp_path / broker
    root.mkdir()
    registration = tmp_path / "registration.json"
    atomic_write(registration, {})
    raw = dict(case="a", symbol="AUDUSD", day=str(DAY), decision=1, coords=[],
               resolved=2, touch=False, continuation=None)
    atomic_write(root / "observations.jsonl", raw)
    atomic_write(root / "historical.jsonl", {})
    receipt = dict(registration=audit.digest(registration), run="test",
                   observations=audit.digest(root / "observations.jsonl"),
                   ledger=audit.digest(root / "historical.jsonl"))
    atomic_write(root / "receipt.json", receipt)
    cache = AuditCache(tmp_path, "revision")
    rules = dict(reference="prior", variants=dict(adaptive={}))
    cache.put(cache.key("history", broker, receipt, rules), dict(rows=[], report=[], flow={}))
    part = dict(file="tick", sha256=hashlib.sha256(b"original").hexdigest())
    (root / "tick").write_bytes(b"tampered")
    class Ticks:
        def __init__(self, cfg):
            self.root, self.parts = root, {("AUDUSD", str(DAY)): part}
        def open_feed(self, *args):
            pass
    monkeypatch.setattr(audit, "TickAudit", Ticks)
    with pytest.raises(ValueError, match="Changed tick archive"):
        audit.history(tmp_path, broker, dict(run="test", end=str(DAY)), rules, tmp_path, "revision")


def test_incremental_and_fresh_two_day_replays_match(tmp_path, monkeypatch):
    """Stub broker IO and signal detection. Run the actual model, cache and chronological join."""
    broker, symbol = audit.REACH_KEY
    key = broker, symbol
    first = date(2024, 1, 8)
    second = first + timedelta(days=1)
    source = tmp_path / "source"
    doc = dict(first_session=str(first))
    atomic_write(tmp_path / "registration.json", doc)
    manifest = source / "captures" / broker / "fixture/ticks/manifest.json"
    atomic_write(manifest, dict(basis="bid/ask integer 1e-5", partitions=[]))
    receipts = source / "prospective" / broker
    for d in (first, second):
        atomic_write(receipts / f"{d}.json", dict(day=str(d), quotes=audit.digest(manifest),
                     calendar="fixture", sessions=[dict(symbol=symbol)]))

    def verified(doc, roots, name, d, index, verify_ticks):
        assert verify_ticks
        return ([audit.digest(receipts / f"{d}.json")], []) if name == broker else None

    def example(d):
        t = stamp(d, 3)
        return dict(broker=broker, symbol=symbol, case=str(d), day=str(d), decision=t,
                    resolved=t+180, coords=[0.2]*9, touch=False, continuation=None)

    flow = dict(distance=4, seconds=90, movement=19, gaps=1, reach=dict(rate=.25, mean_points=5.0))

    def history(*args):
        rows = [example(first - timedelta(days=i)) for i in range(60, 0, -1)]
        pop = [Observation(**{k: r[k] for k in Observation.__dataclass_fields__}) for r in rows]
        for row in rows:
            row.update(baseline=dict(touch=0.2, continuation=None), before_liquidity=.2,
                       before_reach=.2, liquidity=.2)
        return [(rows, {key: pop}, {key: {r["decision"]: flow for r in rows}}, [], True)]

    calls = []

    def scan(b, d, item, market, rules, cal, fresh, ticks):
        calls.append(d)
        row = example(d)
        fresh.append(row)
        ticks.flow[key][row["decision"]] = flow
        return dict(day=str(d), cases=[dict(observation=0)])

    monkeypatch.setattr(audit, "study_root", lambda: tmp_path)
    monkeypatch.setattr(audit, "inputs", lambda: [source, tmp_path, tmp_path])
    monkeypatch.setattr(audit, "checked", lambda *args: doc)
    monkeypatch.setattr(audit, "source_day", verified)
    monkeypatch.setattr(audit, "histories", history)
    monkeypatch.setattr(audit, "pinned_calendar", lambda *args: None)
    monkeypatch.setattr(audit, "audit_session", scan)
    cache = tmp_path / "cache"
    one = audit.audit(first, cache_dir=cache)
    two = audit.audit(second, cache_dir=cache)
    assert calls == [first, second] and two["observations"] == 62
    assert one["sessions"][0] == two["sessions"][0]
    assert two["sessions"][1]["cases"][0]["forecast"]["touch"]["days"] == 61
    assert two == audit.audit(second, cache_dir=cache) and calls == [first, second]
    assert two == audit.audit(second) and calls == [first, second]*2
    path = receipts / f"{first}.json"
    atomic_write(path, dict(json.loads(path.read_bytes()), revision=2))
    assert two != audit.audit(second, cache_dir=cache)
    assert calls == [first, second]*3
