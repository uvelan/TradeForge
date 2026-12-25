"""Synthetic delivery adapters only. No secrets, accounts, remote calls or actual notifications."""
from concurrent.futures import ThreadPoolExecutor
import json

from fastapi import HTTPException
import pytest
from pydantic import ValidationError

from research_backend.app import db, event_store as events
from research_backend.app.markets import providers, store

BASE = 1_780_000_000_000


@pytest.fixture
def clock(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "synthetic.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    now = [BASE]
    monkeypatch.setattr(providers, "now", lambda: now[0])
    monkeypatch.setattr(events, "_binding", lambda: None)
    return now


def sample(n=1, **extra):
    return dict(key=f"{n:064x}", stage="FILL", severity="INFO", mode="PAPER", at_ms=BASE,
                venue="NSE", symbol="M&M", reason="CONFIRMED", lesson="paper.reservations.v1") | extra


def emit(n=1, **extra):
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return events.emit(conn, **sample(n, **extra))


def configure(**changes):
    req = events.Preferences(**(events.get_preferences() | changes))
    return events.save_preferences(req)


def delivery(channel="DESKTOP", after=0):
    event = events.page(after=after, limit=1)["items"][0]
    return next(d for d in event["deliveries"] if d["channel"] == channel)


def test_inbox_default_and_group_transaction_rollback(clock, monkeypatch):
    assert events.get_preferences() == dict(revision=0, desktop=False, mobile=False, binding=None,
                                           stages=[], symbols=[], severities=[])
    monkeypatch.setattr(events, "_binding", lambda: pytest.fail("Disabled channel accessed"))
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO desk_policy VALUES('sample','{}')")
        events.emit(conn, **sample())
        raise RuntimeError("Simulated domain failure")
    assert not db.rows("SELECT * FROM desk_policy")
    assert not db.rows("SELECT * FROM desk_report")
    first = emit()
    assert first["seq"] == 1 and emit() == first
    with pytest.raises(HTTPException):
        emit(stage="OPEN")
    assert events.page()["latest"] == 1
    assert delivery("INBOX")["state"] == "DELIVERED"
    for channel in events.CHANNELS:
        assert delivery(channel)["state"] == "DISABLED"
        assert not events.claim(channel)


def test_concurrent_idempotent_publication_and_bounded_rewind(clock):
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(emit, [1, 2, 3, 2, 3, 1, 4, 5]))
    assert len({r["seq"] for r in results}) == 5
    first = events.page(limit=2)
    emit(6, stage="CLOSED", at_ms=BASE-2000)
    second = events.page(after=first["items"][-1]["seq"], through=first["through"])
    assert [item["seq"] for item in first["items"]+second["items"]] == list(range(1, 6))
    assert second["latest"] == 6 and second["through"] == 5
    assert events.page(after=5)["items"][0]["stage"] == "CLOSED"
    assert events.page(through=0)["items"] == []
    for params in ({"through": 9}, {"after": -1}, {"after": 5, "through": 3}, {"limit": 0}):
        with pytest.raises(HTTPException):
            events.page(**params)


def test_filters_and_channel_identity(clock, monkeypatch):
    monkeypatch.setattr(events, "_binding", lambda: "a"*64)
    configure(stages=["FILL"], symbols=["M&M"], severities=["INFO"], desktop=True, mobile=True)
    emit(1, stage="REJECTED")
    emit(2, symbol="TEST")
    emit(3, severity="WARNING")
    emit(4)
    assert [delivery(after=i)["state"] for i in range(4)] == ["FILTERED"]*3+["QUEUED"]
    desk = events.claim("DESKTOP")
    mobile = events.claim("MOBILE")
    assert desk["id"] != mobile["id"]
    assert desk["event"] == mobile["event"] == emit(4)
    assert mobile["binding"] == "a"*64
    assert events.complete("DESKTOP", desk["token"], True)["state"] == "DELIVERED"
    failure = events.complete("MOBILE", mobile["token"], False, "MOBILE_UNCERTAIN")
    assert failure["state"] == "FAILED"
    assert delivery("DESKTOP", 3)["state"] == "DELIVERED"
    assert delivery("MOBILE", 3)["reason"] == "MOBILE_UNCERTAIN"
    clock[0] += 60000
    assert not events.claim("MOBILE")


def test_grouping_stays_bounded_and_critical_notices_are_independent(clock):
    configure(desktop=True)
    for n in range(1, events.GROUP_MAX+2):
        emit(n)
    emit(80, severity="CRITICAL")
    emit(81, severity="CRITICAL")
    assert len(events.page()["items"]) == events.GROUP_MAX+3
    claims = []
    for n in (80, 81, 1, events.GROUP_MAX+1):
        claim = events.claim("DESKTOP")
        assert claim["event"]["key"] == sample(n)["key"]
        assert not events.claim("DESKTOP")
        assert events.valid("DESKTOP", claim["token"])
        ack = events.complete("DESKTOP", claim["token"], True)
        assert ack == events.complete("DESKTOP", claim["token"], True)
        with pytest.raises(HTTPException):
            events.complete("DESKTOP", claim["token"], False)
        assert not events.valid("DESKTOP", claim["token"])
        claims.append(claim)
        clock[0] += events.RATE_MS
    assert [c["count"] for c in claims] == [1, 1, events.GROUP_MAX, 1]
    assert all(delivery(after=i)["state"] == "DELIVERED" for i in range(events.GROUP_MAX+3))
    assert not events.claim("DESKTOP")


def test_concurrent_leases_expiry_and_superseded_consent(clock):
    configure(desktop=True)
    emit()
    with ThreadPoolExecutor(3) as pool:
        claims = [c for c in pool.map(events.claim, ["DESKTOP"]*3) if c]
    original, = claims
    clock[0] = original["expires_ms"]
    assert not events.valid("DESKTOP", original["token"])
    with pytest.raises(HTTPException):
        events.complete("DESKTOP", original["token"], True)
    next_claim = events.claim("DESKTOP")
    assert next_claim["attempts"] == 2 and next_claim["id"] == original["id"]
    assert next_claim["token"] != original["token"]
    with pytest.raises(HTTPException):
        events.complete("DESKTOP", original["token"], True)
    stale = events.get_preferences()
    configure(desktop=False)
    with pytest.raises(HTTPException):
        events.save_preferences(events.Preferences(**stale))
    configure(desktop=True)
    assert not events.valid("DESKTOP", next_claim["token"])
    assert events.complete("DESKTOP", next_claim["token"], True)["state"] == "SUPERSEDED"
    assert delivery()["state"] == "SUPERSEDED"
    clock[0] += 100000
    assert events.claim("DESKTOP") is None


def test_failed_adapter_is_redacted_retried_and_terminal(clock):
    configure(desktop=True)
    emit()
    for attempt, delay in enumerate([*events.BACKOFF_MS, 0], 1):
        claim = events.claim("DESKTOP")
        assert claim["attempts"] == attempt
        status = events.complete("DESKTOP", claim["token"], False, "sensitive test content")
        assert status["reason"] == "DELIVERY_FAILED"
        if delay:
            assert status["state"] == "RETRY"
            clock[0] += delay-1
            assert events.claim("DESKTOP") is None
            clock[0] += 1
    clock[0] += 1_000_000
    assert not events.claim("DESKTOP")
    assert delivery()["state"] == "FAILED"
    assert "sensitive" not in json.dumps(events.page())
    for table in ("desk_policy", "desk_report"):
        assert "sensitive" not in str(db.rows("SELECT * FROM " + table))


def test_mobile_pin_change_fences_active_and_queued_notices(clock, monkeypatch):
    with pytest.raises(HTTPException):
        configure(mobile=True)
    pin = ["a"*64]
    monkeypatch.setattr(events, "_binding", lambda: pin[0])
    initial = configure(mobile=True)
    assert initial["binding"] and initial["binding"] != pin[0]
    emit(1, severity="WARNING")
    emit(2, severity="WARNING")
    active = events.claim("MOBILE")
    pin[0] = "b"*64
    current = events.get_preferences()
    assert current["revision"] != initial["revision"] and not current["mobile"]
    assert not events.valid("MOBILE", active["token"])
    with pytest.raises(HTTPException):
        events.save_preferences(events.Preferences(**initial))
    with pytest.raises(HTTPException):
        configure(mobile=True, binding=initial["binding"])
    configure(mobile=True)
    clock[0] += 1000
    assert events.claim("MOBILE") is None
    assert delivery("MOBILE", 1)["state"] == "SUPERSEDED"
    assert events.complete("MOBILE", active["token"], False)["reason"] == "BINDING_CHANGED"
    emit(3, severity="CRITICAL")
    assert events.claim("MOBILE")["binding"] == pin[0]


def test_mobile_throttle_and_uncertain_expiry_never_resend(clock, monkeypatch):
    monkeypatch.setattr(events, "_binding", lambda: "c"*64)
    configure(mobile=True)
    emit(1)
    first = events.claim("MOBILE")
    events.complete("MOBILE", first["token"], False, "RATE_LIMITED", retry_after=120)
    emit(2, severity="CRITICAL")
    clock[0] += 119999
    assert not events.claim("MOBILE")
    clock[0] += 1
    critical = events.claim("MOBILE")
    assert critical["event"]["seq"] == 2
    clock[0] = critical["expires_ms"]
    assert delivery("MOBILE", 1)["reason"] == "MOBILE_UNCERTAIN"
    retry = events.claim("MOBILE")
    assert retry["id"] == first["id"]
    assert events.complete("MOBILE", retry["token"], False, "MOBILE_REJECTED")["state"] == "FAILED"
    clock[0] += 100000
    assert not events.claim("MOBILE")


@pytest.mark.parametrize("bad", [
    {"stage": "private text"}, {"reason": "https://example.invalid/private"}, {"venue": "OTHER"},
    {"mode": "LIVE"}, {"symbol": "API#KEY"}, {"key": "fake"}, {"lesson": "a?b=c"},
])
def test_untrusted_free_text_is_never_saved(clock, bad):
    with pytest.raises(ValidationError):
        emit(**bad)
    assert events.page()["latest"] == 0


@pytest.mark.parametrize("damage", ["restored", "missing", "invalid"])
def test_revoked_or_corrupt_settings_never_block_the_exit_or_reenable_sending(clock, damage):
    configure(desktop=True)
    key = events.PREFIX + "preferences"
    old = db.one("SELECT payload FROM desk_policy WHERE key=?", (key,))["payload"]
    configure(desktop=False)
    with db.transaction() as conn:
        if damage == "missing":
            conn.execute("DELETE FROM desk_policy WHERE key=?", (key,))
        else:
            conn.execute("UPDATE desk_policy SET payload=? WHERE key=?",
                         (old if damage == "restored" else "{", key))
    assert not events.get_preferences()["desktop"]
    emit(stage="CLOSED", severity="CRITICAL")
    assert delivery("INBOX")["state"] == "DELIVERED" and delivery()["state"] == "DISABLED"
    assert not events.claim("DESKTOP")
    assert configure(desktop=True)["desktop"]
    emit(2, stage="CLOSED")
    assert events.claim("DESKTOP")["event"]["seq"] == 2


def test_mobile_outage_does_not_disable_desktop(clock, monkeypatch):
    pin = ["e"*64]
    monkeypatch.setattr(events, "_binding", lambda: pin[0])
    configure(desktop=True, mobile=True)
    emit(1, severity="WARNING")
    pin[0] = None
    assert not events.get_preferences()["mobile"]
    emit(2, severity="WARNING")
    claim = events.claim("DESKTOP")
    assert claim["event"]["seq"] == 1
    events.complete("DESKTOP", claim["token"], True)
    pin[0] = "e"*64
    clock[0] += 1000
    assert events.claim("DESKTOP")["event"]["seq"] == 2
    assert delivery("MOBILE", 1)["state"] == "DISABLED"


def test_rolled_back_delivery_pointer_cannot_resend_or_revalidate(clock, monkeypatch):
    monkeypatch.setattr(events, "_binding", lambda: "e"*64)
    configure(mobile=True)
    emit()
    queued = db.rows("SELECT * FROM desk_policy")
    job = events.claim("MOBILE")
    active = db.rows("SELECT * FROM desk_policy")
    assert events.complete("MOBILE", job["token"], True)["state"] == "DELIVERED"
    clock[0] += 2000
    for stale in (active, queued):
        with db.transaction() as conn:
            conn.executemany("INSERT OR REPLACE INTO desk_policy VALUES(?,?)",
                             [(row["key"], row["payload"]) for row in stale])
        assert not events.valid("MOBILE", job["token"])
        assert events.claim("MOBILE") is None
        assert delivery("MOBILE")["reason"] == "DELIVERY_EVIDENCE_INVALID"
        assert delivery("INBOX")["state"] == "DELIVERED"
    emit(2)
    assert events.claim("MOBILE")["event"]["seq"] == 2


def test_malformed_or_redirected_token_fails_closed(clock):
    configure(desktop=True)
    emit(1, severity="WARNING")
    emit(2, severity="WARNING")
    token = events.claim("DESKTOP")["token"]
    other = delivery(after=1)["id"]
    for raw in ('{', '[]', json.dumps({"id": other})):
        with db.transaction() as conn:
            conn.execute("UPDATE desk_policy SET payload=? WHERE key=?",
                         (raw, events.PREFIX + "token/DESKTOP/" + token))
        assert not events.valid("DESKTOP", token)
        with pytest.raises(HTTPException):
            events.complete("DESKTOP", token, True)
        assert delivery(after=1)["state"] == "QUEUED"


def test_emit_rejects_readonly_begin_transaction(clock):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        with pytest.raises(HTTPException) as exc:
            events.emit(conn, **sample())
        assert exc.value.status_code == 409
    assert events.page()["latest"] == 0
    assert emit()["seq"] == 1


def test_tokens_pruned_on_complete_and_expired_claim(clock):
    configure(desktop=True)
    emit(1, severity="WARNING")
    emit(2, severity="WARNING")
    emit(3, severity="WARNING")
    first = events.claim("DESKTOP")
    first_key = events.PREFIX + "token/DESKTOP/" + first["token"]
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (first_key,))
    assert events.complete("DESKTOP", first["token"], True)["state"] == "DELIVERED"
    # Overlapping claim/complete on job 2 must not evict job 1's replay token before expires_ms.
    clock[0] += events.RATE_MS
    second = events.claim("DESKTOP")
    second_key = events.PREFIX + "token/DESKTOP/" + second["token"]
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (first_key,))
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (second_key,))
    assert events.complete("DESKTOP", second["token"], True)["state"] == "DELIVERED"
    assert events.complete("DESKTOP", first["token"], True)["state"] == "DELIVERED"
    # At job 1's expiry, job 1's token is pruned while job 2's unexpired token stays.
    clock[0] = first["expires_ms"]
    third = events.claim("DESKTOP")
    third_key = events.PREFIX + "token/DESKTOP/" + third["token"]
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (first_key,)) is None
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (second_key,))
    # At job 2's expiry, job 2's completed token is pruned cleanly.
    clock[0] = second["expires_ms"]
    assert events.claim("DESKTOP") is None
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (second_key,)) is None
    # Reclaiming an expired SENDING lease replaces and removes its old token immediately.
    clock[0] = third["expires_ms"]
    reclaimed = events.claim("DESKTOP")
    assert reclaimed["token"] != third["token"]
    assert db.one("SELECT key FROM desk_policy WHERE key=?", (third_key,)) is None
    assert events.complete("DESKTOP", reclaimed["token"], True)["state"] == "DELIVERED"
    clock[0] = reclaimed["expires_ms"]
    assert events.claim("DESKTOP") is None
    assert db.one(
        "SELECT key FROM desk_policy WHERE key=?",
        (events.PREFIX + "token/DESKTOP/" + reclaimed["token"],),
    ) is None


def test_binding_and_corrupt_evidence_log_sanitized_warnings(tmp_path, monkeypatch, caplog):
    import logging
    from research_backend.app import event_credentials

    monkeypatch.setattr(db, "DATABASE", tmp_path / "warnings.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)
    monkeypatch.setattr(providers, "now", lambda: BASE)

    def broken_binding():
        raise RuntimeError("TOP_SECRET_CREDENTIAL_VALUE")

    monkeypatch.setattr(event_credentials, "binding", broken_binding)
    with caplog.at_level(logging.WARNING, logger=events.__name__):
        assert events._binding() is None
    assert "TOP_SECRET_CREDENTIAL_VALUE" not in caplog.text
    assert "RuntimeError" in caplog.text

    # Corrupt preferences evidence triggers sanitized warning without payload leakage.
    monkeypatch.setattr(events, "_binding", lambda: None)
    caplog.clear()
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO desk_report VALUES(?,?,?,?)",
            ("0" * 64, events.PREFIX + "preferences", BASE, '{"settings":{"secret":"SECRET_PREF"}}'),
        )
    with caplog.at_level(logging.WARNING, logger=events.__name__):
        events.get_preferences()
    assert "SECRET_PREF" not in caplog.text
    assert "HTTPException" in caplog.text
