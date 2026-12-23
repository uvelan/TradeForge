"""Synthetic desk facts in a private SQLite profile."""

from datetime import UTC, datetime

import pytest

from research_backend.app import db
from research_backend.app.markets import store
from research_backend.app.markets.contracts import canonical, digest
from research_backend.app.markets.research_facts import headlines

NOW = 1_750_000_000_000
DAY = 86_400_000


@pytest.fixture
def facts(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATABASE", tmp_path / "facts.sqlite3")
    with db.transaction() as conn:
        conn.execute("CREATE TABLE journal_entries(id TEXT PRIMARY KEY)")
        store.install(conn)

    def insert(*rows):
        with db.transaction() as conn:
            conn.executemany(
                "INSERT INTO desk_fact(id,venue,symbol,kind,known,payload,received) VALUES(?,?,?,?,?,?,?)",
                rows,
            )

    return insert


def story(title, *, symbol="TEST", kind="NEWS", known=NOW, received=NOW, venue="NSE", **fields):
    payload = {
        "title": title, "venue": venue, "symbol": symbol, "kind": kind,
        "published": datetime.fromtimestamp(known / 1000, UTC).isoformat(timespec="milliseconds"),
        "source": "https://example.invalid/story", "values": {}, **fields,
    }
    return digest(payload), venue, symbol, kind, known, canonical(payload), received


def test_busy_venue_cannot_displace_issuer_or_macro(facts):
    issuer = story("New notice", known=NOW - DAY)
    macro = story("New notice", symbol="*", kind="MACRO", known=NOW - DAY)
    facts(issuer, macro, *(story(f"Unrelated {i}", symbol="OTHER") for i in range(513)))
    result = headlines("NSE", ["TEST", "EMPTY"], NOW)
    assert set(result) == {"TEST", "EMPTY", "*"}
    assert result["EMPTY"] == {"items": [], "omitted": 0}
    for scope, row in [("TEST", issuer), ("*", macro)]:
        assert result[scope] == {"items": [{
            "id": row[0], "title": "New notice", "published": "2025-06-14T15:06:40.000+00:00",
            "source": "https://example.invalid/story",
        }], "omitted": 0}


def test_visibility_precedes_ranking_and_counts(facts):
    current = story("Visible at cutoff")
    facts(
        current,
        story("Stale", known=NOW - DAY - 1),
        story("Later publication", known=NOW + 1),
        story("Later receipt", received=NOW + 1),
        story("Archive", archival=True),
        story("Other venue", venue="BSE"),
        story("Other kind", kind="DELIVERY"),
    )
    result = headlines("NSE", ["TEST"], NOW)
    assert [item["id"] for item in result["TEST"]["items"]] == [current[0]]
    assert result["TEST"]["omitted"] == 0
    assert result["*"] == {"items": [], "omitted": 0}


def test_reprints_deduplicated_before_independent_limits(facts):
    newest = story("Rate update", source="https://example.invalid/new")
    facts(
        newest,
        story(" RATE UPDATE ", known=NOW - 1),
        story("Rate update", symbol="*"),
        *(story(f"Issuer {i}", known=NOW - i) for i in range(2, 8)),
        *(story(f"Macro {i}", symbol="*", known=NOW - i) for i in range(1, 6)),
    )
    result = headlines("NSE", ["TEST"], NOW)
    assert [item["title"] for item in result["TEST"]["items"]] == [
        "Rate update", "Issuer 2", "Issuer 3", "Issuer 4", "Issuer 5",
    ]
    assert result["TEST"]["items"][0]["id"] == newest[0]
    assert result["TEST"]["omitted"] == 2
    assert result["*"]["items"][0]["title"] == "Rate update"
    assert result["*"]["omitted"] == 1


def test_receipt_then_id_break_ties_and_revisions_remain_visible(facts):
    base = dict(known=NOW - 100, kind="EARNINGS", occurs="2025-06-15T15:00:00Z")
    old = story("Result", **base, received=NOW - 10, values={"eps": 3})
    first = story("Result", **base, values={"eps": 4})
    second = story("Result", **base, values={"eps": 4}, source="https://example.invalid/b")
    late = story("Result", **base, received=NOW - 1, values={"eps": 4}, source="https://example.invalid/c")
    facts(old, first, second, late)
    items = headlines("NSE", ["TEST"], NOW)["TEST"]["items"]
    assert [item["id"] for item in items] == [max(first[0], second[0]), old[0]]
