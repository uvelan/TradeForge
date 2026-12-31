"""Rehearse recovery in a new profile with synthetic events and an optional WSL cluster."""

import json
import os
import shutil
import socket
import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from research_backend.app import db, event_store, paper_ledger
from research_backend.app.markets import calendar, eligibility, instrument_registry, providers
from scripts import baseline_files, forex_backup, qualification_ledger
from tradeforge.database import open_database

STAMP = int(datetime(2026, 2, 3, 10, tzinfo=UTC).timestamp() * 1000)


def _seed(now):
    calendar.save(calendar.Override(venue="NSE", day="2026-02-03", closed=True, reference="synthetic closure"))
    items = [dict(venue="FX", symbol=symbol, provider="MT5", provider_symbol=symbol + ".demo",
                  tick_size=1, lot_size=100000, quantity_step=1000, order_types=["MARKET"],
                  settlement="FX_SPOT", fx_schedule="NEW_YORK_17", permitted_use="PAPER",
                  publication_delay_ms=0) for symbol in ("EURUSD", "GBPUSD")]
    registry = instrument_registry.register(instrument_registry.Registration(day="2026-02-03", instruments=items))
    paper_ledger.create(paper_ledger.Account(portfolio="restore", currency="USD", capital=1000000, risk_limit=10000))
    holds = []
    for i, item in enumerate(registry["instruments"]):
        quote = eligibility.Quote(**{k: item[k] for k in ("identity", "provider", "provider_symbol", "mapping_version")},
                                  observed_ms=STAMP, received_ms=STAMP, bid=99999, ask=100000, transport="CONNECTED")
        proposal = paper_ledger.Proposal(registry_id=registry["id"], quote=quote, side="BUY", quantity=1000,
                                         stop=99000, target=102000, fee_per_side=10, slippage=0, expires_ms=STAMP+60000)
        hold = paper_ledger.reserve("restore", f"reserve-{i}", proposal)
        assert hold["status"] == "RESERVED"
        holds.append((hold["reservation"], quote))
    key, quote = holds[0]
    settings = event_store.get_preferences()
    event_store.save_preferences(event_store.Preferences(revision=settings["revision"], desktop=True))
    now[0] += 1
    fill = paper_ledger.Fill(reservation=key, action="ENTRY", fill_id="synthetic-fill", quantity=1000,
                             price=100000, fee=10, quote=quote.model_copy(update=dict(
                                 observed_ms=now[0], received_ms=now[0])))
    first = paper_ledger.fill("restore", "enter", fill)
    assert first["status"] == "OPEN"
    job = event_store.claim("DESKTOP")
    assert job["event"]["key"] == first["receipt"]
    ack = event_store.complete("DESKTOP", job["token"], True)
    assert ack["state"] == "DELIVERED"
    assert paper_ledger.unprice("restore", "stale", key)["status"] == "UNPRICED"
    return fill, first, job["token"], ack


def _audit():
    account = paper_ledger.audit("restore")
    with db.transaction() as conn:
        sequence = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
        events = conn.execute(f"SELECT id,kind,payload FROM desk_report WHERE kind=? ORDER BY {sequence}",
                              (paper_ledger.KIND + "restore",)).fetchall()
    proof = qualification_ledger.audit(events, account)
    assert proof["cash_minor"] == 999990 and proof["commands"] == 5
    assert proof["pending"] == proof["open"] == proof["unpriced"] == 1
    day = calendar.schedule("NSE", datetime(2026, 2, 3).date())
    assert day.closed and day.reference == "synthetic closure"
    return proof, event_store.page()["latest"]


def _retry(receipts):
    fill, entry, token, ack = receipts
    before = _audit()
    assert paper_ledger.fill("restore", "enter", fill) == entry
    assert event_store.complete("DESKTOP", token, True) == ack
    with pytest.raises(HTTPException) as conflict:
        event_store.complete("DESKTOP", token, False, "UNAVAILABLE")
    assert conflict.value.status_code == 409 and _audit() == before


@pytest.fixture
def sealed(tmp_path, monkeypatch):
    source = tmp_path / "source"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(source))
    now = [STAMP]
    monkeypatch.setattr(providers, "now", lambda: now[0])
    monkeypatch.setattr(providers, "client", lambda *a: pytest.fail("Unexpected network access"))
    open_database(source).dispose()
    path = source / "research/tradeforge.sqlite3"
    path.parent.mkdir(exist_ok=True)
    monkeypatch.setattr(db, "DATABASE", path)
    db.initialize()
    receipts = _seed(now)
    before = _audit()
    for name, content in [("midnight-history/tape.csv", "time,bid,ask\n0,10,11\n"),
                          ("midnight-calendar-v2/override.ics", "BEGIN:VCALENDAR\nEND:VCALENDAR\n"),
                          ("research/crt-ny-forward/model/version.json", json.dumps({"version": 2, "fixture": True}))]:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    packet = tmp_path / "sealed"
    manifest = baseline_files.capture(source, packet)
    assert manifest["files"] == 3
    backup = forex_backup.create(source, tmp_path / "backups")
    return backup, packet, manifest, receipts, before


def test_independent_reopen_and_rollback(sealed, tmp_path, monkeypatch):
    backup, packet, manifest, receipts, before = sealed
    restored = forex_backup.restore(backup, tmp_path / "restored")
    external = tmp_path / "restored-sidecars"
    shutil.copytree(packet, external)
    assert baseline_files.verify(external) == manifest
    with monkeypatch.context() as switch:
        switch.setattr(db, "DATABASE", restored / "research/tradeforge.sqlite3")
        assert _audit() == before
        _retry(receipts)
    assert _audit() == before


def test_no_publication_after_interrupted_copy_or_corrupt_manifest(sealed, tmp_path, monkeypatch):
    backup, packet, _, _, before = sealed
    target = tmp_path / "incomplete"
    copy = shutil.copyfile
    with monkeypatch.context() as fault:
        def interrupted(src, dst):
            copy(src, dst)
            raise OSError("Interrupted import")
        fault.setattr(shutil, "copyfile", interrupted)
        with pytest.raises(OSError, match="Interrupted import"):
            forex_backup.restore(backup, target)
    assert not target.exists() and not list(tmp_path.glob("restoring-*"))
    index = backup / forex_backup.MANIFEST
    corrupt = json.loads(index.read_bytes())
    corrupt["files"]["research/tradeforge.sqlite3"] = "0" * 64
    index.write_text(json.dumps(corrupt), encoding="utf-8")
    with pytest.raises(ValueError):
        forex_backup.restore(backup, target)
    assert not target.exists()
    (packet / "files/midnight-history/tape.csv").unlink()
    with pytest.raises(ValueError, match="mismatch"):
        baseline_files.verify(packet)
    assert _audit() == before


@pytest.fixture
def occupied_first_port(monkeypatch):
    # WSL has its own loopback namespace. Exercise the real bind failure on Linux.
    if os.name == "nt":
        yield
        return
    from scripts import research_store_check as store

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        occupied = listener.getsockname()[1]
        alternatives = [p for p in store._candidate_ports() if p != occupied]
        monkeypatch.setattr(store, "_candidate_ports", lambda: [occupied, *alternatives[:2]])
        yield


@pytest.mark.skipif(os.getenv("TF_DISPOSABLE_PG16") != "1", reason="Opt in to disposable PostgreSQL 16")
def test_consistent_pg_dump_interruption_retry_and_post_restore_accounting(sealed, occupied_first_port):
    from scripts.research_restore import rehearsal

    backup, packet, manifest, receipts, before = sealed
    assert forex_backup.verify(backup) and baseline_files.verify(packet) == manifest
    with rehearsal(backup / "research/tradeforge.sqlite3") as size:
        assert size > 0 and _audit() == before
        _retry(receipts)
    assert _audit() == before
