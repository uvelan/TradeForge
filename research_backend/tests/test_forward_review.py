"""Review projections exercise the actual recorder, account and journal APIs."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from research_backend.app import db, domain
from research_backend.app.forward_review import metrics
from research_backend.tests.test_forward import (
    LIMITS,
    ORDER,
    ROOT,
    control,
    post,
    rec,
    store,
)
from research_backend.tests.test_forward import tape as tape  # noqa: PLC0414 -- pytest fixture

REVIEW = ROOT + "/review"
LESSONS = REVIEW + "/lessons"


def finish(tape, client, *, partial=False, bid=110030, fee=0, side="BUY"):
    tape.start()
    key = post(client, ROOT, tape.config(limits=LIMITS | {"fee_cents_per_lot": fee}))[
        "id"
    ]
    cmd = f"{ROOT}/{key}/commands"
    order = ORDER | {"side": side}
    if partial:
        order.update(partial_points=20, partial_bps=5000)
    post(client, cmd, control("ORDER", order=order))
    tape.add(late=True)
    assert store.step(key)
    if partial:
        tape.add(110050)
        assert store.step(key)
    post(client, cmd, control("HALT"))
    tape.add(bid)
    assert store.step(key)
    rec.finish(tape.key, "STOPPED")
    return key


def review(client, *keys):
    return post(client, REVIEW, {"runs": list(keys)})


def test_partial_is_one_trade_and_fees_counted_once(tape, client):
    key = finish(tape, client, partial=True, fee=100)
    data = review(client, key)
    (t,) = data["trades"]
    assert [f["kind"] for f in t["fills"]] == ["ENTRY", "REDUCE", "CLOSE"]
    entry, partial, close = t["fills"]
    assert t["gross"] == 40 * (partial["quantity"] // 1000) + 20 * (
        close["quantity"] // 1000
    )
    assert t["fees"] == sum((f["quantity"] + 999) // 1000 for f in t["fills"])
    assert t["net"] == t["gross"] - t["fees"] == data["summary"]["net"]
    assert t["risk"] == entry["risk"] and t["r"] == round(t["net"] / entry["risk"], 4)
    assert data["sessions"][0]["late"] == 1
    assert data["summary"]["profit_factor"] is None
    assert data["summary"]["closed"] == 1
    assert data["groups"]["strategy"][0]["group"] == "Manual"
    assert review(client, key) == data


def test_pooled_sessions_are_chronological_and_not_compounded(tape, client):
    one = finish(tape, client)
    two = finish(tape, client, bid=110020, side="SELL")
    data = review(client, two, one)
    assert data == review(client, one, two)
    assert [t["net"] for t in data["trades"]] == [1000, -1500]
    assert data["summary"] == {
        "closed": 2,
        "wins": 1,
        "losses": 1,
        "flat": 0,
        "net": -500,
        "fees": 0,
        "closed_drawdown": 1500,
        "longest_loss_streak": 1,
        "expectancy": -250,
        "profit_factor": 0.6667,
        "mean_r": -0.05,
    }
    assert len(data["groups"]["side"]) == 2
    assert len(client.get(REVIEW + "/accounts").json()) == 2
    assert client.post(REVIEW, json={"runs": [one, one]}).status_code == 409
    assert client.post(REVIEW, json={"runs": [one] * 13}).status_code == 422


def test_rejects_mixed_limits_and_overlapping_periods(tape, client):
    stamp = tape.now
    a = finish(tape, client)
    b = finish(tape, client, fee=100)
    assert "limits" in client.post(REVIEW, json={"runs": [a, b]}).text
    tape.now = stamp
    c = finish(tape, client)
    assert "Overlapping" in client.post(REVIEW, json={"runs": [a, c]}).text


def test_no_active_or_unpriced_account(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    post(client, f"{ROOT}/{key}/commands", control("ORDER", order=ORDER))
    tape.add()
    assert store.step(key)
    assert client.post(REVIEW, json={"runs": [key]}).status_code == 409
    rec.finish(tape.key, "STOPPED")
    assert store.step(key)
    assert client.get(ROOT + "/" + key).json()["state"]["status"] == "UNPRICED"
    assert client.get(REVIEW + "/accounts").json() == []
    assert client.post(REVIEW, json={"runs": [key]}).status_code == 409


def test_empty_account_reports_no_ratios(tape, client):
    tape.start()
    key = post(client, ROOT, tape.config())["id"]
    post(client, f"{ROOT}/{key}/commands", control("HALT"))
    data = review(client, key)
    assert data["summary"] == metrics([])
    assert data["trades"] == []
    assert all(
        data["summary"][k] is None for k in ("mean_r", "profit_factor", "expectancy")
    )


def lesson(data):
    return {
        "run": data["trades"][0]["run"],
        "chain": data["sessions"][0]["receipt"]["chain"],
        "seq": data["trades"][0]["seq"],
        "revision": 0,
        "note": "Wait for confirmation",
        "tags": ["timing", "timing"],
        "verdict": "DEVIATION",
    }


def test_atomic_review_race_corrections_and_stable_digest(tape, client):
    key = finish(tape, client)
    data = review(client, key)
    note = lesson(data)
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: post(client, LESSONS, note), range(2))
    assert a == b
    assert review(client, key)["tags"] == {"timing": 1}
    assert (
        client.post(LESSONS, json=note | {"note": "Stale correction"}).status_code
        == 409
    )
    correction = note | {
        "revision": 1,
        "note": "Retest the exit rule",
        "tags": ["exit"],
    }
    b = post(client, LESSONS, correction)
    assert b != a
    result = review(client, key)
    assert result["reviewed"] == 1 and result["tags"] == {"exit": 1}
    assert result["digest"] == data["digest"]
    assert [r["journal_id"] for r in result["lessons"]] == [
        a["journal_id"],
        b["journal_id"],
    ]
    assert len(db.rows("SELECT * FROM journal_entries")) == 2
    assert "Retest the exit rule" in domain.JOURNAL_FILE.read_text(encoding="utf-8")


def test_rejects_wrong_evidence_and_tampered_account(tape, client):
    key = finish(tape, client)
    note = lesson(review(client, key))
    for override in ({"seq": 2}, {"chain": "0" * 64}):
        assert client.post(LESSONS, json=note | override).status_code == 409
    with db.transaction() as conn:
        conn.execute(
            "UPDATE forward_heads SET state=json_set(state,'$.cash',1) WHERE run=?",
            (key,),
        )
    assert client.post(LESSONS, json=note).status_code == 409
    assert client.post(REVIEW, json={"runs": [key]}).status_code == 409
    assert not db.rows("SELECT * FROM journal_entries")


def test_journal_failure_rolls_back(tape, client, monkeypatch):
    note = lesson(review(client, finish(tape, client)))
    original = domain.insert_journal

    def fail(*args):
        original(*args)
        raise ValueError("forced rollback")

    monkeypatch.setattr(domain, "insert_journal", fail)
    assert client.post(LESSONS, json=note).status_code == 409
    assert not db.rows("SELECT * FROM journal_entries")
    assert not db.rows("SELECT * FROM forward_lessons")


def test_automated_profile_keeps_frozen_comparison_separate(tape, client):
    version = post(client, "/api/strategies/v1", client.get(ROOT + "/template").json())[
        "version_id"
    ]
    tape.start()
    tape.run()
    ref = post(client, ROOT, tape.config(mode="BACKTEST", versions=[version]))["id"]
    for _ in range(10):
        if not store.step(ref):
            break
    assert client.post(REVIEW, json={"runs": [ref]}).status_code == 409
    tape.now += 60000
    tape.start()
    run = post(client, ROOT, tape.config(versions=[version], benchmark=ref))["id"]
    tape.run(run)
    assert store.step(run)
    data = review(client, run)
    assert not data["profile"]["managed"]
    assert data["sessions"][0]["benchmark"]["id"] == ref
    assert data["sessions"][0]["benchmark"]["delta"] == 0
    assert (
        data["summary"]["closed"]
        == client.get(ROOT + "/" + ref).json()["metrics"]["closed"]
        > 0
    )
    assert {t["strategy"] for t in data["trades"]} == {version}


def test_report_and_journal_survive_new_process(tape, client):
    key = finish(tape, client)
    post(client, LESSONS, lesson(review(client, key)))
    expected = review(client, key)
    worker = """
import json,sys
from pathlib import Path
sys.modules["MetaTrader5"]=None
from research_backend.app import db,forward_review
db.DATABASE=Path(sys.argv[1])
print(json.dumps(forward_review.report(forward_review.Selection(runs=[sys.argv[2]]))))
"""
    proc = subprocess.run(
        [sys.executable, "-c", worker, str(db.DATABASE), key],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(proc.stdout) == expected


def test_materialization_failure_has_retryable_receipt(tape, client, monkeypatch):
    key = finish(tape, client)
    note = lesson(review(client, key))

    def fail():
        raise OSError("test")

    with monkeypatch.context() as m:
        m.setattr(domain, "journal_materialize", fail)
        error = client.post(LESSONS, json=note)
        assert error.status_code == 503
    saved = post(client, LESSONS, note)
    assert saved["journal_id"] in error.text
    assert len(review(client, key)["lessons"]) == 1
    assert note["note"] in domain.JOURNAL_FILE.read_text(encoding="utf-8")


def test_source_change_and_modified_fill_are_blocked(tape, client):
    key = finish(tape, client)
    note = lesson(review(client, key))
    with db.transaction() as conn:
        conn.execute(
            "UPDATE quote_recordings SET feed_id='changed' WHERE id=?", (tape.key,)
        )
    assert "Pinned recording" in client.post(REVIEW, json={"runs": [key]}).text
    with db.transaction() as conn:
        conn.execute(
            "UPDATE quote_recordings SET feed_id='fixture-only' WHERE id=?", (tape.key,)
        )
        # Simulate a damaged local file beyond the normal append-only constraint.
        conn.execute("DROP TRIGGER protect_forward_events_update")
        conn.execute(
            "UPDATE forward_events SET payload=json_set(payload,'$.net',0) WHERE run=? AND seq=?",
            (key, note["seq"]),
        )
    assert (
        "Ledger reconciliation failed" in client.post(REVIEW, json={"runs": [key]}).text
    )
    assert client.post(LESSONS, json=note).status_code == 409
    assert not db.rows("SELECT * FROM journal_entries")
