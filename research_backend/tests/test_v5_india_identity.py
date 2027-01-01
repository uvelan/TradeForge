"""The historical reproduction must continue failing in the same two specific ways."""

from scripts.public_catalog import announcements


def test_original_blank_symbol_and_displacement(monkeypatch):
    from research_backend.app.markets import research_lab as lab

    (item,) = announcements(b"""<rss><channel><item><title>EXAMPLE announces results</title>
        <link>https://nsearchives.nseindia.com/example.pdf</link>
        <pubDate>Fri, 02 Jan 2026 10:00:00 +0530</pubDate></item></channel></rss>""")
    assert item[1] == ""
    target = dict(
        symbol="EXAMPLE", kind="NEWS", known=1000, title=item[3], published=item[4], source=item[5], id="original"
    )
    rows = [target]
    monkeypatch.setattr(lab.intelligence, "enrich", lambda rows, *_: [dict(r, sector="Example") for r in rows])
    monkeypatch.setattr(lab.intelligence, "facts", lambda venue, cutoff, limit: rows[:limit])

    def desk():
        return lab.desk("NSE", ["EXAMPLE"], 2000)

    assert len(desk()["companies"]["EXAMPLE"]["news"]) == 1
    rows[:0] = [dict(target, symbol="OTHER", id=str(i), known=1500) for i in range(513)]
    assert desk()["companies"]["EXAMPLE"]["news"] == []
    rows[:] = [dict(target, symbol=item[1] or "*")]
    assert not desk()["companies"]["EXAMPLE"]["news"] and len(desk()["macro"]) == 1


def snapshot(cutoff=100, venue="NSE", position=100, horizon="swing"):
    from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot

    return Snapshot(
        scope=Scope(venue=venue, subject="issuer", horizon=horizon, cutoff_ms=cutoff),
        profile="india",
        principal="user",
        id="sample",
        position=position,
        epochs=Epochs(**dict.fromkeys(Epochs.model_fields, 1)),
        expires_ms=cutoff + 50,
    )


def listing(**changes):
    from research_backend.app.india_workspace import Listing

    return Listing(
        **(
            dict(
                issuer="issuer",
                isin="IN1",
                symbol="NEW",
                exchange_id="100",
                series="EQ",
                sector="sector",
                venue="NSE",
                source="register",
                known_ms=40,
                committed=20,
                starts_ms=1,
                ends_ms=1000,
                status="active",
                membership="N500",
                lot=1,
                tick=1,
            )
            | changes
        )
    )


def notice(**changes):
    from research_backend.app.india_news.identity import Notice

    return Notice(
        **(
            dict(
                source="nse",
                origin="filing",
                item="report",
                version="v1",
                predecessor=None,
                change="original",
                authoritative=True,
                document_kind="filing",
                kind="issuer",
                venue="NSE",
                exchange_id="100",
                citation="ref",
                title="Results",
                content_sha256="a" * 64,
                published_ms=20,
                received_ms=23,
                parsed_ms=25,
                embargo_ms=0,
                committed_by_ms=26,
                receipt_position=1,
                committed=2,
                precision_ms=1,
                uncertainty_ms=0,
                archival=False,
            )
            | changes
        )
    )


def test_identity_has_no_implicit_wildcard_and_no_future_links():
    from research_backend.app.india_news.identity import resolve

    now = snapshot()
    assert resolve(notice(exchange_id=None), (listing(),), now).state == "unresolved"
    assert resolve(notice(exchange_id=None, kind="general"), (), now).state == "general"
    assert resolve(notice(), (listing(),), snapshot(39)).state == "unresolved"
    assert resolve(notice(), (listing(),), snapshot(position=19)).state == "unresolved"
    old = listing(symbol="OLD", ends_ms=30)
    reused = listing(symbol="OLD", starts_ms=30, isin="IN2", issuer="other", exchange_id="200")
    rows = (old, reused, listing(starts_ms=30), listing(venue="BSE", exchange_id="B", membership="BSE-mapped"))
    assert resolve(notice(symbol="OLD"), rows, now).issuer == "issuer"
    assert resolve(notice(symbol="OLD"), rows, snapshot(venue="BSE")).issuer == "issuer"
    assert resolve(notice(symbol="OLD", isin="IN2"), rows, now).state == "unresolved"
    assert resolve(notice(series="BE"), rows, now).state == "unresolved"
    assert resolve(notice(), (listing(status="suspended"),), now).state == "unresolved"
    assert resolve(notice(), (listing(), listing(issuer="other")), now).state == "unresolved"


def test_revision_precedence_and_syndication():
    from research_backend.app.india_news.identity import history

    original = notice(receipt_position=5, committed=6)
    changed = notice(version="v2", change="amended", predecessor="v1", content_sha256="b" * 64)
    copied = tuple(notice(source=f"copy{i}", receipt_position=7, committed=8) for i in range(6))
    assert history((changed, original), snapshot(position=3)).state == "conflict"
    result = history((changed, original, changed, *copied), snapshot())
    assert result.head == changed and len(result.versions) == 2 and result.versions[1] == original
    deleted = notice(version="v3", predecessor="v2", change="retracted")
    assert history((deleted,), snapshot()).state == "retracted"
    assert history((deleted, original, changed), snapshot()).state == "retracted"
    restored = notice(version="v4", predecessor="v3", change="reinstated")
    assert history((deleted, restored, changed, original), snapshot()).head == restored
    assert (
        history((original, changed, changed.model_copy(update={"version": "branch"})), snapshot()).state == "conflict"
    )
    assert history((original, notice(content_sha256="d" * 64)), snapshot()).state == "conflict"
