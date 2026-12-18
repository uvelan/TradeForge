"""No network, live terminal or mutable broker profile needed."""
from datetime import UTC, date, datetime, timedelta
import json
import sqlite3

import numpy as np
import pytest

from research_backend.app.midnight_market import NY, stamp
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
            raise OSError("secret URL")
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
        return np.array([[stamp(DAY)*1000, 1, 2], [(stamp(DAY, 5) + (0 if late else 60))*1000, 1, 2]])
    monkeypatch.setattr(daily, "read_quotes", quotes)
    with pytest.raises(ValueError, match="not published"):
        daily.check_capture(tmp_path, "exness", DAY)
    manifest["partitions"].append(parts[0])
    atomic_write(tmp_path / "manifest.json", manifest)
    with pytest.raises(ValueError, match="Duplicate"):
        daily.check_capture(tmp_path, "exness", DAY)


def test_stop_prevents_download_scoring_and_publication(tmp_path, monkeypatch):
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
    import hashlib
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
