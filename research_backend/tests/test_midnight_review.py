"""Regression checks for archive provenance and simultaneous paper publication."""
from datetime import date
import json
import sys
from threading import Event, Thread
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts import midnight_archive as archive, midnight_daily as daily, midnight_monitor as study, midnight_paper as paper


def test_empty_mt5_session_is_missing_and_cannot_be_scored(tmp_path, monkeypatch):
    mt = SimpleNamespace(initialize=lambda **_: True, shutdown=lambda: None, COPY_TICKS_ALL=0,
                         account_info=lambda: SimpleNamespace(server="MetaQuotes-Demo"),
                         terminal_info=lambda: SimpleNamespace(connected=True), copy_ticks_range=lambda *_: [])
    monkeypatch.setitem(sys.modules, "MetaTrader5", mt)
    day = date(2026, 12, 25)
    monkeypatch.setattr(sys, "argv", ["archive", str(tmp_path), "--start", str(day), "--end", str(day)])
    archive.main()
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    current = [p for p in manifest["partitions"] if p["day"] == str(day)]
    assert {p["symbol"] for p in current} == set(archive.SYMBOLS)
    assert all("error" in part and "file" not in part for part in current)
    assert not list(tmp_path.glob("*.parquet"))
    with pytest.raises(ValueError, match="Missing current session") as exc:
        daily.check_capture(tmp_path, "brokers-mt5", day)
    assert daily.provider_delay(exc.value)


@pytest.mark.parametrize("preexisting", [True, False])
def test_mt5_never_certifies_unowned_files_or_changed_feed(tmp_path, monkeypatch, preexisting):
    path = tmp_path / "AUDUSD-2024-08-07.parquet"
    if preexisting:
        pq.write_table(pa.table({"unrelated": [1]}), path)
    server = "MetaQuotes-Demo"

    def copy(*args):
        nonlocal server
        server = "Other" if not preexisting else server
        return []

    mt = SimpleNamespace(initialize=lambda **_: True, shutdown=lambda: None, COPY_TICKS_ALL=0,
                         account_info=lambda: SimpleNamespace(server=server),
                         terminal_info=lambda: SimpleNamespace(connected=True), copy_ticks_range=copy)
    monkeypatch.setitem(sys.modules, "MetaTrader5", mt)
    monkeypatch.setattr(sys, "argv", ["archive", str(tmp_path), "--start", "2024-08-07", "--end", "2024-08-07"])
    with pytest.raises((RuntimeError, ValueError, SystemExit)):
        archive.main()
    assert not (tmp_path / "manifest.json").exists()
    if preexisting:
        assert pq.read_table(path).column_names == ["unrelated"]


def test_no_new_paper_publication_after_stop_returns(tmp_path, monkeypatch):
    """Force a stop into the gap between planning and the atomic file link."""
    day = "2024-08-07"
    broker = "brokers-mt5"
    study.publish(tmp_path / "registration.json", {})
    registration = dict(paper.identity(tmp_path), registered="2024-08-01T12:00:00+00:00")
    study.publish(tmp_path / "paper/registration.json", registration)
    study.publish(tmp_path / "prospective" / broker / f"{day}.json", {})
    result = dict(first_session=day, last=day, sessions=1, scope="prospective", broker=broker, ledger=[])
    monkeypatch.setattr(study, "performance", lambda *args, **kwargs: result)
    stopped = Event()
    def emergency_stop():
        paper.stop(tmp_path)
        stopped.set()
    thread = Thread(target=emergency_stop)
    publish = study.publish
    def race(path, payload):
        if path.name == f"{day}.json":
            thread.start()
            assert not stopped.wait(0.4), "The stop returned before the in-flight write"
        publish(path, payload)
    monkeypatch.setattr(study, "publish", race)
    paper.portfolio(tmp_path, [], broker, "prospective", publish=True)
    thread.join(5)
    assert stopped.is_set()


def test_paper_rejects_a_newer_directory_than_the_verified_snapshot(tmp_path, monkeypatch):
    broker = "brokers-mt5"
    study.publish(tmp_path / "registration.json", {})
    registration = dict(paper.identity(tmp_path), registered="2024-08-01T12:00:00+00:00")
    study.publish(tmp_path / "paper/registration.json", registration)
    study.publish(tmp_path / "prospective" / broker / "2024-08-07.json", {})
    result = dict(first_session="2024-08-07", last=None, sessions=0, scope="prospective", broker=broker, ledger=[])
    monkeypatch.setattr(study, "performance", lambda *args, **kwargs: result)
    with pytest.raises(ValueError, match="snapshot"):
        paper.portfolio(tmp_path, [], broker, "prospective", publish=True)
    assert not (tmp_path / "paper" / broker / "2024-08-07.json").exists()


def test_source_verification_is_once_per_chain_per_poll(monkeypatch, tmp_path):
    calls = []
    def horizon(folder, doc):
        calls.append(folder)
        return len(calls), "tail"
    monkeypatch.setattr(study, "next_day", horizon)
    index = study.SourceIndex()
    assert [index.horizon(tmp_path, {}) for _ in range(60)] == [1] * 60
    assert study.SourceIndex().horizon(tmp_path, {}) == 2
