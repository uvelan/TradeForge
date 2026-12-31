"""Redacted V3.1 captures only. No external files, credentials or operational store."""

import json
import socket
import sqlite3
from copy import deepcopy
from datetime import UTC, datetime

import pytest

from research_backend.app.replay.reports.frozen import (
    BOOKS,
    HOUR,
    capture,
    collection,
    digest,
    fingerprint,
    project,
    render,
)
from research_backend.app.replay.reports.frozen_ledger import chronology, ledger, money


def pack(obj):
    return (json.dumps(obj) + "\n").encode()


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds")


def fixture():
    end = HOUR * 3 + 1000
    limit = dict(capital_cents=10000, fee_cents=4)
    window = dict(
        start=0,
        end=24 * HOUR,
        id="test",
        head="base",
        entry_cutoff=23 * HOUR,
        policy=dict(pairs=["X"], books=BOOKS, limits=limit, risk_per_order_cents=109),
    )
    files = {
        "fx/window.json": pack(window),
        "india/window.json": pack(dict(start=1, head="base", session=end + 1, limits={})),
        "review/native.json": pack(dict(fx=dict(at=end + 50, audit={}), india=dict(books={}))),
        "fx/status.json": pack(dict(at=5)),
        "india/status.json": pack(dict(at=5)),
    }
    for i in range(1, 5):
        t = (i - 1) * HOUR + 100
        tape = pack(dict(at=t, ok=True, q={"X": [t, 10, 11]}))
        files[f"fx/tape-{i:02}.jsonl"] = tape
        if i == 4:
            break
        decisions = pack(dict(kind="boundary", close=i * HOUR - 60000, pair="X", status="NO_SIGNAL"))
        files[f"fx/decisions-{i:02}.jsonl"] = decisions
        files[f"fx/hour-{i:02}.json"] = pack(
            dict(
                hour=i,
                at=i * HOUR,
                roll=8 * HOUR,
                window_sha256=digest(files["fx/window.json"]),
                tape_sha256=digest(tape),
                decisions_sha256=digest(decisions),
                states={"NO_SIGNAL": 1},
            )
        )
    obs = dict(
        active=False,
        matched=10,
        scan="IDLE",
        status="CLOSED",
        scored=0,
        fills=0,
        open=0,
        pending=0,
        due=0,
        unpriced=0,
        unsettled=0,
        reserved=0,
        diff=0,
        errors={},
    )
    event = dict(at=3 * HOUR - 10, received=3 * HOUR - 11, venues=dict(NSE=obs, BSE=obs))
    files["india/events.jsonl"] = pack(event)
    files["india/hour-03.json"] = pack(
        dict(end=3 * HOUR, window_sha=digest(files["india/window.json"]), digest=digest(pack(event)), samples=1)
    )
    books = [
        dict(name=n, attempts_used={}, cash=10000, realized_total=0, pending=0, open=0, unpriced=0, held_cents=0)
        for n in BOOKS
    ]
    files["review/cutoff.json"] = pack(
        dict(
            head="base",
            cancelled=iso(end),
            fx_last=iso(t),
            completed_fx=dict(verified=3),
            partial=dict(
                hour=4, at=t, polls=1, roll=8 * HOUR, branches=books, parents=0, assessed=0, states={"MISSING": 1}
            ),
            books={n: dict(results={}, postings={}, net=0) for n in BOOKS},
            summary=dict(
                polls=4,
                contacts=4,
                expected=10802,
                gaps=10798,
                healthy=1,
                assessed=3,
                states={"NO_SIGNAL": 3, "MISSING": 1},
            ),
            india=dict(
                verified=1,
                partial_contacts=0,
                end=iso(event["at"]),
                venues={v: dict(status={"CLOSED": 1}) for v in ("NSE", "BSE")},
            ),
        )
    )
    return files


def test_capture_deterministic_read_only(tmp_path, monkeypatch):
    files = fixture()
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    folders = [tmp_path / k for k in ("review", "fx", "india")]
    pin = fingerprint(files)[0]

    def denied(*args, **kwargs):
        pytest.fail("unexpected external effect")

    monkeypatch.setattr(sqlite3, "connect", denied)
    monkeypatch.setattr(socket, "socket", denied)
    monkeypatch.setattr(type(tmp_path), "write_bytes", denied)
    report = project(capture(*folders), pin)
    assert report == project(dict(reversed(list(files.items()))), pin)
    assert render(report) == render(project(capture(*folders), pin))
    assert "Current readiness is unknown" in render(report)
    assert report["india"]["venues"]["BSE"]["setups"] is None
    assert report["fx"]["permission_now"] is False
    late = dict(run="test", capture=pin, sequence=1, event_ms=1, received_ms=4 * HOUR, id="fill")
    assert project(files, pin, iter([late]))["lifecycle"]["addendum"]["evidence"] == [late]
    assert report["historical_families"] == {"Original": None, "V3": None}
    assert fingerprint(capture(*folders))[0] == pin
    files.pop("fx/tape-04.jsonl")
    with pytest.raises(ValueError, match="untrusted"):
        project(files, pin)


def test_conflict_and_extra_hour():
    files = fixture()
    files["fx/decisions-02.jsonl"] *= 2
    with pytest.raises(ValueError, match="integrity"):
        project(files, fingerprint(files)[0])
    files["fx/hour-04.json"] = b"{}"
    with pytest.raises(ValueError, match="inventory"):
        project(files, fingerprint(files)[0])


def test_rejection_late_partial_and_missing_receipt():
    rejected = dict(id="1", event_ms=1, received_ms=3, sequence=1, kind="rejected")
    fill = dict(id="2", event_ms=2, received_ms=11, sequence=2, kind="partial")
    original = chronology([rejected], 10)
    after = chronology([fill, rejected, fill], 10)
    assert original["verified"] == after["verified"] == [rejected]
    assert after["addendum"]["unresolved"] and after["addendum"]["evidence"] == [fill]
    with pytest.raises(ValueError, match="conflicting"):
        chronology([rejected, dict(fill, id="1")], 10)
    with pytest.raises(ValueError, match="order"):
        chronology([rejected, dict(fill, sequence=1)], 10)
    for ts in (None, 0):
        assert chronology([dict(fill, received_ms=ts)], 10)["count"] is None
    with pytest.raises(ValueError, match="conflicting"):
        chronology([fill, dict(fill, kind="closed")], 10)
    with pytest.raises(ValueError, match="ambiguous"):
        chronology([rejected, dict(rejected, id="3")], 10)


def test_age_and_missing_poll_break_continuity():
    w = dict(start=0, entry_cutoff=HOUR, policy=dict(pairs=["X"]))
    rows = [dict(at=t, ok=True, q={"X": [t, 10, 11]}) for t in range(1000, 62000, 1000)]
    rows.append(dict(at=65000, ok=True, q={"X": [65000, 10, 11]}))
    result, _ = collection(rows, w, HOUR, 65000)
    assert result["feed_ready"] == 2 and result["unavailable"] == 1
    assert result["last_distinct"]["X"]["observed_ms"] == 61000
    with pytest.raises(ValueError, match="poll order"):
        collection(rows[::-1], w, HOUR, 65000)


def test_cancelled_reservation_consumes_last_attempt():
    name = BOOKS[0]
    forms = {"a": dict(instrument="X", close_ms=1)}
    posting = dict(kind="posting", parent="a", branch=name, cash_cents=10000)
    reserve = dict(posting, tick=dict(ms=3, seq=1), revision=1, action="RESERVED", quote_id="X-2")
    cancel = dict(
        posting, tick=dict(ms=5, seq=2), revision=2, action="CANCELLED", reason="RISK_INCREASE", quote_id=None
    )
    block = dict(kind="result", branch=name, parent="a", at_ms=1, status="no_trade", reason="RISK_INCREASE")
    rows = [("r", reserve), ("c", cancel), ("b", block)]
    args = (forms, 10, {3: {"X": 2}, 5: {}}, dict(capital_cents=10000, fee_cents=4))
    view = ledger(name, rows, *args)
    assert view["attempts_used"] == ["X"] and view["outcomes"]["a"]["reserved"]
    assert view["outcomes"]["a"]["pre_decision_permission"] is None
    with pytest.raises(ValueError, match="crossed"):
        ledger(name, [*rows[:2], ("b", dict(block, currency="INR"))], *args)
    with pytest.raises(ValueError, match="post-terminal"):
        ledger(name, [rows[-1], *rows[:2]], *args)
    with pytest.raises(ValueError, match="ambiguous"):
        ledger(name, rows + [deepcopy(rows[-1])], *args)


def test_alternative_books_unknown_families_and_costs():
    t = dict(branch=BOOKS[0], currency="USD", parent="p", gross_cents=-110, fees_cents=8, net_cents=-118)
    assert money(BOOKS[0], [t])["net_cents"] == -118
    for other in (t, dict(t, branch=BOOKS[1]), dict(t, currency="INR"), dict(t, net_cents=-126)):
        with pytest.raises(ValueError):
            money(BOOKS[0], [t, other])
    with pytest.raises(ValueError):
        money("unknown", [])


def test_registered_gap_tolerance_is_separate_from_continuous_samples():
    w = dict(start=1000, entry_cutoff=HOUR, policy=dict(pairs=["X"]))
    rows = [dict(at=t, ok=True, q={"X": [t, 10, 11]}) for t in range(1000, 122000, 1000) if t != 60000]
    result, _ = collection(rows, w, HOUR, 121000)
    assert result["gaps"] == 1 and result["feed_ready"] == 61
    assert result["legacy_gap_ms"] == 2500
    assert result["continuous_ready"] == 1
    assert result["continuous_samples_ms"] == [[121000, 121000]]
    files = fixture()
    assert "2,500 ms" in render(project(files, fingerprint(files)[0]))


@pytest.mark.parametrize("field", ["cash", "held_cents", "pending", "open", "unpriced", "polls"])
def test_inconsistent_partial_snapshot(field):
    files = fixture()
    cut = json.loads(files["review/cutoff.json"])
    partial = cut["partial"]
    target = partial if field == "polls" else partial["branches"][0]
    target[field] = 123
    files["review/cutoff.json"] = pack(cut)
    with pytest.raises(ValueError, match="partial polls|terminal balances"):
        project(files, fingerprint(files)[0])


def test_relabelled_tail_row_cannot_change_completed_hour():
    files = fixture()
    row = json.loads(files["fx/tape-04.jsonl"])
    row["at"] = 3 * HOUR - 1
    files["fx/tape-04.jsonl"] = pack(row)
    with pytest.raises(ValueError, match="tape interval"):
        project(files, fingerprint(files)[0])


@pytest.mark.parametrize("close", [3, 9])
def test_preformation_reservation_cannot_consume_attempt(close):
    name = BOOKS[0]
    forms = {"a": dict(instrument="X", close_ms=close)}
    posting = dict(kind="posting", parent="a", branch=name, cash_cents=10000)
    reserve = dict(posting, tick=dict(ms=3, seq=1), revision=1, action="RESERVED", quote_id="X-2")
    cancel = dict(
        posting, tick=dict(ms=5, seq=2), revision=2, action="CANCELLED", quote_id=None, reason="RISK_INCREASE"
    )
    block = dict(kind="result", branch=name, parent="a", at_ms=close, status="no_trade", reason="RISK_INCREASE")
    with pytest.raises(ValueError, match="before formation"):
        ledger(
            name,
            [("r", reserve), ("c", cancel), ("b", block)],
            forms,
            10,
            {3: {"X": 2}, 5: {}},
            dict(capital_cents=10000, fee_cents=4),
        )


@pytest.mark.parametrize("amount", [-999, 1.5, True])
def test_invalid_boundary_counts(amount):
    files = fixture()
    cut = json.loads(files["review/cutoff.json"])
    cut["partial"]["states"]["MISSING"] = cut["summary"]["states"]["MISSING"] = amount
    files["review/cutoff.json"] = pack(cut)
    with pytest.raises(ValueError):
        project(files, fingerprint(files)[0])


@pytest.mark.parametrize(
    ("entry", "delay", "exit_ms", "gap", "valid"),
    [
        (100, 0, 100, None, False),
        (349, 0, 351, None, False),
        (350, 0, 350, None, False),
        (350, 0, 355, 355, False),
        (350, 0, 356, 355, True),
        (350, 0, 351, None, True),
        (30099, 0, 30100, None, True),
        (30099, 1, 30101, None, False),
        (30100, 0, 30101, None, False),
        (30101, 0, 30102, None, False),
    ],
)
def test_settled_path_must_use_later_executable_quotes(entry, delay, exit_ms, gap, valid):
    name = BOOKS[0]
    forms = {"a": dict(instrument="X", close_ms=99, side="BUY")}
    samples = {}
    rows = []

    def record(action, at, cash, observed=None):
        observed = at if observed is None else observed
        revision = len(rows) + 1
        samples.setdefault(at, {"X": observed})
        rows.append(
            (
                str(revision),
                dict(
                    kind="posting",
                    parent="a",
                    branch=name,
                    tick=dict(ms=at, seq=revision),
                    revision=revision,
                    action=action,
                    quote_id=None if action == "UNPRICED" else f"X-{observed}",
                    cash_cents=cash,
                    reason="RECOVERY" if gap else "STOP",
                ),
            )
        )

    record("RESERVED", 100, 10000)
    record("OPEN", entry + delay, 9996, entry)
    if gap:
        record("UNPRICED", gap, 9996)
    record("CLOSED", exit_ms, 9988)
    rows.append(
        (
            "result",
            dict(
                kind="result",
                branch=name,
                parent="a",
                at_ms=99,
                status="settled",
                reason="RECOVERY" if gap else "STOP",
                entry_ms=entry,
                exit_ms=exit_ms,
                posted_ms=exit_ms,
                entry_price=1003,
                exit_price=999,
                gross_cents=-4,
                fees_cents=8,
                net_cents=-12,
            ),
        )
    )
    args = (name, rows, forms, 31000, samples, dict(capital_cents=10000, fee_cents=4, latency_ms=250))
    if valid:
        assert ledger(*args)["net_cents"] == -12
        with pytest.raises(ValueError, match="fill chronology"):
            ledger(*args, entry_cutoff=entry)
        with pytest.raises(ValueError, match="fill chronology"):
            ledger(*args, rollover=entry + 300000)
    else:
        with pytest.raises(ValueError, match="fill chronology"):
            ledger(*args)
