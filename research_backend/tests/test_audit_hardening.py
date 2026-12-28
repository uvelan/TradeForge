"""Compatibility checks for replay boundaries and immutable review uploads."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sqlite3

import pytest


def review_payload(client, plan):
    trade = client.post("/api/trades", json=plan).json()
    package = client.post(f"/api/ai/exports/{trade['id']}").json()
    return {"package_id": package["package_id"], "trade_decision_id": trade["id"],
            "plan_version": 1, "assessment": "SUPPORTED", "limitations": ["Résumé 📈"]}


def submit(client, body):
    return client.post("/api/ai/reviews", content=body, headers={"Content-Type": "application/json"})


def test_review_size_is_byte_exact_and_checked_before_validation(client, plan):
    body = json.dumps(review_payload(client, plan), ensure_ascii=False).encode()
    exact = body + b" " * (1_000_000 - len(body))
    response = submit(client, exact)
    assert response.status_code == 201, response.text
    review_id = response.json()["id"]
    assert client.get(f"/api/ai/reviews/{review_id}/original").content == exact
    assert submit(client, exact + b" ").status_code == 413
    assert submit(client, iter([b"x" * 500_000, b"x" * 500_001])).status_code == 413
    assert submit(client, b'{"bad":').status_code == 422
    assert submit(client, b'{"field":1,"field":2}').status_code == 422
    assert submit(client, b'{"field":NaN}').status_code == 422
    assert submit(client, b'{"field":1e999}').status_code == 422
    assert submit(client, br'{"field":"\ud800"}').status_code == 422
    deep = submit(client, b"[" * 65 + b"0" + b"]" * 65)
    assert deep.status_code == 422 and deep.json()["detail"] == "Invalid review JSON"
    assert client.get("/api/ai/reviews/missing/submissions").status_code == 404
    assert len(client.get(f"/api/ai/reviews/{review_id}/submissions").json()["items"]) == 1


def test_each_accepted_review_submission_is_immutable_and_traceable(client, plan):
    payload = review_payload(client, plan)
    raw = json.dumps(payload, ensure_ascii=False).encode()
    equivalent = json.dumps(payload, indent=4).encode()
    submissions = [submit(client, body).json() for body in (raw, raw, equivalent)]
    assert [item["classification"] for item in submissions] == ["NEW_REVIEW", "EXACT_DUPLICATE", "EQUIVALENT_JSON"]
    assert len({item["id"] for item in submissions}) == 1
    assert len({item["submission_id"] for item in submissions}) == 3
    base = f"/api/ai/reviews/{submissions[0]['id']}/submissions"
    page = client.get(base, params={"limit": 2}).json()
    assert client.get(base, params={"after": 2**63}).status_code == 422
    assert client.get(base, params={"after": 2**63 - 1}).json() == {"items": [], "next_cursor": None}
    items = page["items"] + client.get(base, params={"after": page["next_cursor"]}).json()["items"]
    for item, body in zip(items, (raw, raw, equivalent), strict=True):
        assert item["validation"] == "ACCEPTED"
        assert item["sha256"] == hashlib.sha256(body).hexdigest()
        assert client.get(f"{base}/{item['id']}/original").content == body
    changed = submit(client, json.dumps({**payload, "assessment": "REJECTED"}).encode()).json()
    assert changed["id"] != submissions[0]["id"]
    assert changed["classification"] == "NEW_REVIEW"
    assert submit(client, equivalent).json()["classification"] == "EXACT_DUPLICATE"
    assert client.get(f"/api/ai/reviews/{changed['id']}/submissions/{items[0]['id']}/original").status_code == 404
    assert client.get(f"/api/ai/reviews/{submissions[0]['id']}/original").content == raw

    from research_backend.app.db import transaction
    with pytest.raises(sqlite3.IntegrityError, match="immutable record"):
        with transaction() as db:
            db.execute("DELETE FROM ai_review_submissions WHERE id=?", (items[0]["id"],))


@pytest.mark.parametrize("conflict", ["id", "sequence"])
def test_receipt_cannot_be_replaced(client, plan, conflict):
    from research_backend.app.db import transaction

    raw = json.dumps(review_payload(client, plan)).encode()
    result = submit(client, raw).json()
    uid = result["submission_id"] if conflict == "id" else "replacement"
    sequence = 1 if conflict == "sequence" else 2
    with transaction() as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable record"):
            db.execute("""INSERT OR REPLACE INTO ai_review_submissions
                (id,review_id,sequence,body,sha256,submitted_at,classification)
                VALUES(?,?,?,?,?,?,?)""", (uid, result["id"], sequence, b"{}", "bad", "now", "NEW_REVIEW"))
        assert db.execute("SELECT body FROM ai_review_submissions").fetchone()[0] == raw


def test_receipt_failure_rolls_back_new_review(client, plan):
    from research_backend.app.db import transaction

    raw = json.dumps(review_payload(client, plan)).encode()
    with transaction() as db:
        db.execute("""CREATE TRIGGER refuse_receipt BEFORE INSERT ON ai_review_submissions
                      BEGIN SELECT RAISE(ABORT, 'receipt unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="receipt unavailable"):
        submit(client, raw)
    with transaction() as db:
        for table in ("ai_reviews", "ai_review_originals", "ai_review_integrity", "ai_review_submissions"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_concurrent_review_duplicates_share_one_canonical_record(client, plan):
    raw = json.dumps(review_payload(client, plan)).encode()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: submit(client, raw), range(4)))
    assert all(result.status_code == 201 for result in results)
    submissions = [result.json() for result in results]
    assert len({record["id"] for record in submissions}) == 1
    assert len({record["submission_id"] for record in submissions}) == 4
    items = client.get(f"/api/ai/reviews/{submissions[0]['id']}/submissions").json()["items"]
    assert [item["cursor"] for item in items] == [1, 2, 3, 4]
    assert sorted(record["classification"] for record in submissions) == [
        "EXACT_DUPLICATE", "EXACT_DUPLICATE", "EXACT_DUPLICATE", "NEW_REVIEW"
    ]


def test_pre_migration_review_keeps_first_original(client, plan, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from research_backend.app import db, domain, review_integrity

    pg = Mock()
    pg.execute.return_value.fetchone.return_value = (False,)
    assert not review_integrity.submission_history_available(SimpleNamespace(pg=pg))
    assert "ai_review_submissions" not in db.REQUIRED_PG_TABLES
    raw = json.dumps(review_payload(client, plan)).encode()
    with monkeypatch.context() as patch:
        patch.setattr(domain, "submission_history_available", lambda conn: False)
        patch.setattr(review_integrity, "submission_history_available", lambda conn: False)
        first = submit(client, raw).json()
        duplicate = submit(client, raw + b" ").json()
        assert first["submission_history_available"] is duplicate["submission_history_available"] is False
        assert first["id"] == duplicate["id"] and duplicate["verification"] == "DUPLICATE_IGNORED"
        base = f"/api/ai/reviews/{first['id']}"
        assert client.get(base + "/original").content == raw
        assert client.get(base + "/submissions").status_code == 503
    assert client.get(base + "/submissions").json()["items"] == []
    assert submit(client, raw).json()["classification"] == "EXACT_DUPLICATE"


def test_submission_export_schema_preserves_bytes_and_immutability():
    from contextlib import closing
    from scripts.upgrade_review_submissions import receipt_schema

    table, indexes, triggers, keys = receipt_schema()
    assert keys[0]["target"] == "ai_review_originals"
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE ai_review_originals(review_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO ai_review_originals VALUES ('review')")
        db.execute(table["ddl"])
        db.execute(indexes[0])
        for _, _, ddl in triggers:
            db.execute(ddl)
        body = b'{"test":true}\r\n'
        row = ("submission", "review", 1, body, hashlib.sha256(body).hexdigest(), "now", "NEW_REVIEW")
        db.execute("INSERT INTO ai_review_submissions VALUES(?,?,?,?,?,?,?)", row)
        assert db.execute("SELECT * FROM ai_review_submissions").fetchone() == row
        for statement in ("DELETE FROM ai_review_submissions", "UPDATE ai_review_submissions SET sequence=2"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable record"):
                db.execute(statement)


@pytest.mark.parametrize("damaged", ["triggers", "indexes", "fk"])
def test_repeated_upgrade_rejects_incomplete_export_metadata(damaged):
    from unittest.mock import MagicMock
    from scripts.upgrade_review_submissions import TABLE, VERSION, receipt_schema, upgrade

    table, indexes, triggers, keys = receipt_schema()
    spec = dict(tables={TABLE: table}, indexes=indexes, triggers=triggers, fk=keys)

    def execute(query, *args):
        result = MagicMock()
        if "control.identity" in query:
            result.fetchall.return_value = [("test", VERSION)]
        elif "SELECT spec,report" in query:
            result.fetchone.return_value = (json.dumps(spec), json.dumps({TABLE: [0, "digest"]}))
        elif "to_regclass" in query:
            result.fetchone.return_value = (True,)
        return result

    pg = MagicMock()
    pg.execute.side_effect = execute
    assert upgrade(pg, "test") is False
    spec[damaged].pop()
    with pytest.raises(RuntimeError, match="metadata disagree"):
        upgrade(pg, "test")


def test_bid_check_uses_actual_half_open_candle_intervals():
    from research_backend.app.tick_replay import validate_bid_extremes

    candles = [{"time": 15, "low": 99, "high": 101}, {"time": 75, "low": 106, "high": 109}]
    validate_bid_extremes(candles, [{"time_ms": 75_000, "bid_units": 107, "scale": 1}], 60)
    with pytest.raises(ValueError, match="UTC epoch 15"):
        validate_bid_extremes(candles, [{"time_ms": 74_999, "bid_units": 107, "scale": 1}], 60)

    validate_bid_extremes(candles, [{"time_ms": 135_000, "bid_units": 1, "scale": 1}], 60)
    with pytest.raises(ValueError, match="non-overlapping"):
        validate_bid_extremes([candles[0], dict(candles[1], time=74)], [], 60)
