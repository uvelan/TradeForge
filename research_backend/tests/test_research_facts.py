"""Synthetic desk facts in a private SQLite profile."""

from datetime import UTC, datetime

import pytest

from research_backend.app import db
from research_backend.app.markets import company_history, providers, store
from research_backend.app.markets.company_evidence import Batch
from research_backend.app.markets.contracts import canonical, digest, timestamp
from research_backend.app.markets.research_facts import fundamentals, headlines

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


def test_overnight_ticker_transfer_filters_before_ranking_but_preserves_macro(facts):
    start = timestamp("2025-06-15T00:00:00+05:30")
    new = story("New issuer", known=start)
    facts(*(story(f"Previous owner {i}", known=start-1) for i in range(7)), new,
          story("Independent macro", symbol="*", kind="MACRO", known=start-1))
    for links, expected in [({"TEST": "2025-06-15"}, [new[0]]), ({}, [])]:
        data = headlines("NSE", ["TEST"], NOW, listings=links)
        assert [item["id"] for item in data["TEST"]["items"]] == expected
        assert data["TEST"]["omitted"] == 0 and len(data["*"]["items"]) == 1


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

FILING = dict(
    kind="FILING", key="q4", source="https://example.invalid/report",
    published="2025-05-01T10:00:00Z", period="2025-03-31", frequency="QUARTERLY",
    scope="CONSOLIDATED", currency="INR", unit="PAISE",
    values=dict(revenue=20_000, net_income=1_000, debt=600, equity=300, cash=100, ebitda=200),
)


def submit(monkeypatch, filing=FILING, *, issuer="TEST", sector="Industry", at=NOW):
    source = dict(source="https://example.invalid/company", published="2025-01-01T00:00:00Z",
                  start="2025-01-01")
    rows = [] if filing.get("replaces") else [
        dict(source, kind="LISTING", key="listing", symbol=issuer, venue="NSE", isin=f"INE{issuer}01001"),
        dict(source, kind="SECTOR", key="sector", sector=sector),
    ]
    monkeypatch.setattr(providers, "now", lambda: at)
    batch = Batch(issuer_id=issuer, permitted=True, records=[*rows, filing])
    return company_history.import_records(batch)["ids"][-1]


def test_quarterly_restatement_waits_for_receipt_and_preserves_units(facts, monkeypatch):
    original = submit(monkeypatch)
    missing = fundamentals("TEST", NOW - 1)
    assert missing["filing"] is None
    assert all(r["reason"] and r["value"] is None for r in missing["ratios"].values())
    before = fundamentals("TEST", NOW)
    assert before["filing"]["id"] == original
    assert before["ratios"]["net_margin_pct"] == {"value": 5, "reason": None}
    assert before["ratios"]["debt_to_equity"]["value"] == 2
    assert before["ratios"]["net_debt_to_ebitda"]["reason"] == "Annual EBITDA required."
    amended = dict(FILING, replaces=original, published="2025-06-01T09:00:00Z",
                   values=dict(revenue=0, net_income=-10, operating_cash_flow=-100))
    revision = submit(monkeypatch, amended, at=NOW + 1)
    assert fundamentals("TEST", NOW) == before
    current = fundamentals("TEST", NOW + 1)
    filing = current["filing"]
    assert (filing["id"], filing["replaces"], filing["received_ms"]) == (revision, original, NOW + 1)
    assert (filing["period"], filing["unit"], filing["currency"]) == ("2025-03-31", "PAISE", "INR")
    assert current["ratios"]["net_margin_pct"] == {"value": None, "reason": "REVENUE must be positive."}
    assert current["ratios"]["debt_to_equity"]["reason"] == "Missing statement inputs."
    assert len(current["adverse_effects"]) == 2
    assert current["order_authority"] is False
    canonical(current)


def test_peers_require_same_sector_period_scope_and_frequency(facts, monkeypatch):
    annual = dict(FILING, frequency="ANNUAL")
    submit(monkeypatch, annual)
    submit(monkeypatch, annual, issuer="PEER")
    submit(monkeypatch, annual, issuer="BANK", sector="Banking")
    submit(monkeypatch, issuer="QTRS")
    submit(monkeypatch, dict(annual, scope="STANDALONE"), issuer="SOLO")
    submit(monkeypatch, dict(annual, period="2024-03-31"), issuer="PAST")
    ids = ["TEST", "PEER", "PEER", "BANK", "QTRS", "SOLO", "PAST"]
    rows = fundamentals("TEST", NOW, peers=ids)["peers"]
    assert [r["issuer_id"] for r in rows if not r["reason"]] == ["PEER"]
    assert [r["issuer_id"] for r in rows if r["reason"]] == ["BANK", "PAST", "QTRS", "SOLO"]
    assert next(r for r in rows if r["issuer_id"] == "PEER")["ratios"]["net_debt_to_ebitda"]["value"] == 2.5
    ratios = fundamentals("BANK", NOW)["ratios"]
    for name in ("debt_to_equity", "net_debt_to_ebitda"):
        assert ratios[name]["value"] is None and "unsuitable" in ratios[name]["reason"]


def test_consensus_must_predate_original_publication_even_after_revision(facts, monkeypatch):
    original = submit(monkeypatch)
    amendment = dict(FILING, replaces=original, published="2025-06-01T10:00:00Z")
    submit(monkeypatch, amendment, at=NOW + 1)
    release = timestamp(FILING["published"])
    common = dict(kind="CONSENSUS", occurs=FILING["published"], values={"eps": 4.0},
                  scope="CONSOLIDATED", frequency="QUARTERLY", period=FILING["period"],
                  currency="INR", known=release - 2, received=release - 1)
    facts(
        story("Too late", **(common | {"received": release})),
        story("Another currency", **(common | {"currency": "USD"})),
        story("Other period", **(common | {"frequency": "ANNUAL"})),
        story("Correction date", **(common | {"occurs": amendment["published"]})),
        story("Retrospective", **common, archival=True),
    )
    assert fundamentals("TEST", NOW + 1)["expectation"]["source"] is None
    eligible = story("Earlier receipt", **(common | {"known": release - 3}))
    facts(eligible)
    evidence = fundamentals("TEST", NOW + 1)["expectation"]
    assert evidence["id"] == eligible[0]
    assert evidence["source"] == "https://example.invalid/story"
    assert evidence["received_ms"] < evidence["release_ms"] == release
