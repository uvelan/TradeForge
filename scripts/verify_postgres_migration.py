"""Integration test for a fresh, isolated PostgreSQL cluster. No broker or live profile access."""
from contextlib import ExitStack, closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from sqlalchemy import event
from sqlalchemy.pool import NullPool

from tradeforge import postgres
from tradeforge.catalog import Catalog
from tradeforge.database import open_database
from tradeforge.market import Simulator, Timeframe
from tradeforge.pg_snapshot import export_store
from scripts import postgres_migrate
from scripts.midnight_research_cache import AuditCache


def check_segment_recovery():
    """A physical cut or resumed lease cannot drop or duplicate equal-price observations."""
    from research_backend.app.markets import stream_store as streams, providers

    key, first, second = "e"*64, "a"*32, "b"*32
    stamp = 1770008490000
    events = [dict(identity="f"*64, observed_ms=stamp-10+i//2, received_ms=stamp, ordinal=i%2,
                   bid=100000, ask=100005, kind="QUOTE", source_id="d"*64) for i in range(8)]
    with patch.object(providers, "now", return_value=stamp):
        one = streams.claim(key, first, max_rows=2)
        streams.append(key, first, one["generation"], expected_cursor=0, cursor=stamp-8, rows=events[:4])
        streams.release(key, first, one["generation"])
        two = streams.claim(key, second, max_rows=2)
        assert two["cursor"] == stamp-8 and two["generation"] > one["generation"]
        streams.append(key, second, two["generation"], expected_cursor=stamp-8, cursor=stamp, rows=events[2:])
        streams.release(key, second, two["generation"])
        state = streams.status(key)
        assert state["seq"] == 8 and state["segments"] == 4 and state["duplicates"] == 2
        assert [r["seq"] for r in streams.replay(key, after=3)] == [4, 5, 6, 7, 8]
        streams.audit(key)
    check_feature_prefix()


def check_feature_prefix():
    from research_backend.app.markets import feature_cache as cache, stream_store as streams, providers

    start = 1770008460000
    now = start + 122000
    stream, identity, owner = "1"*64, "2"*64, "3"*32
    quotes = [dict(identity=identity, observed_ms=start + offset, received_ms=now, ordinal=0,
                   bid=100000, ask=100005, kind="QUOTE", source_id="4"*64)
              for offset in (1000,61000,122000)]
    with patch.object(providers, "now", return_value=now):
        lease = stream,owner,streams.claim(stream,owner)["generation"]
        streams.append(*lease,expected_cursor=0,cursor=now,rows=quotes)
        gap = dict(identity=identity,observed_ms=now,received_ms=now,ordinal=0,
                   bid=None,ask=None,kind="GAP",reason="RECONNECT")
        changed = dict(quotes[0],bid=99990,ask=99995)
        state = streams.append(*lease,expected_cursor=now,cursor=now,rows=[gap,changed])
        from research_backend.app import db
        with db.transaction() as conn:
            conn.execute("BEGIN")
            prior = cache.read(conn,stream,identity,at_ms=now,through=3)
            after = cache.read(conn,stream,identity,at_ms=now)
        assert prior["bars"][0]["bid"]["close"] == 100000 and prior["bars"][0]["closed"]
        assert after["bars"][0]["bid"]["close"] == 99990 and after["bars"][0]["revised"]
        assert after["last_gap_seq"] == 4 and after["seq"] == 5
        assert after["checkpoint"] == state["checkpoint"] != prior["checkpoint"]
        assert after["generation"] == lease[2]
        streams.release(*lease)


def check_schedule_handoff():
    """A stale ownership transfer must not overwrite the just-migrated job."""
    import asyncio
    from fastapi import HTTPException
    from research_backend.app import job_ownership as jobs

    current = jobs.preview()
    request = jobs.Transfer(job="MIDNIGHT", venue="FX", owner="MANAGED",
                            revision=current["revision"])
    managed = jobs.transfer(request)
    assert managed["revision"] != current["revision"]
    assert next(j for j in managed["jobs"] if j["job"] == "MIDNIGHT")["owner"] == "MANAGED"
    try:
        jobs.transfer(request)
    except HTTPException as exc:
        assert exc.status_code == 409
    else:
        raise AssertionError("Stale migration accepted")
    # Isolated local aggregate only. No provider, real scheduler or operating profile.
    with patch.object(jobs, "_ready", return_value=True), patch.object(jobs, "now_ms", return_value=1770008400000):
        assert asyncio.run(jobs.poll("MIDNIGHT", "FX"))
        assert not asyncio.run(jobs.poll("MIDNIGHT", "FX"))
        rows = jobs.preview()["jobs"]
        assert next(j for j in rows if j["job"] == "MIDNIGHT")["state"] == "DONE"
    manual = jobs.transfer(jobs.Transfer(job="MIDNIGHT", venue="FX", owner="LEGACY",
                                         revision=managed["revision"]))
    assert all(j["owner"] == "LEGACY" for j in manual["jobs"])


def check_instrument_receipts():
    """Same-clock revisions must retain order across the PostgreSQL adapter."""
    from research_backend.app.markets import instrument_registry as registry, eligibility, providers

    day, stamp = "2026-02-02", 1770008400000
    item = dict(venue="FX", symbol="EURUSD", provider="MT5", provider_symbol="EURUSD.demo",
                tick_size=1, lot_size=100000, quantity_step=1000, order_types=["MARKET"],
                settlement="FX_SPOT", fx_schedule="NEW_YORK_17", permitted_use="PAPER",
                publication_delay_ms=0)
    with patch.object(providers, "now", return_value=stamp):
        first = registry.register(registry.Registration(day=day, instruments=[item]))
        revision = registry.Registration(day=day, instruments=[dict(item, tick_size=2)],
                                         expected_id=first["id"])
        current = registry.register(revision)
        assert current["id"] != first["id"]
        assert registry.register(revision) == registry.latest(day) == current
        assert registry.pinned(first["id"]) == first
        for receipt, replaced in ((first, True), (current, False)):
            preview = eligibility.preview(eligibility.Preview(registry_id=receipt["id"], at_ms=stamp))
            reasons = preview["results"][0]["reasons"]
            assert ("REGISTRY_REPLACED" in reasons) == replaced
            assert "NO_QUOTE" in reasons and not preview["order_authority"]
    return current["id"]


def check_holdings():
    from research_backend.app import holdings
    before = holdings.current()
    preview = holdings.example()
    assert not before["revision"] and preview["preview"] and preview["reconciled"]
    partial = holdings.save_example(holdings.Example(expected_head=None,through=10,consent=True))
    command = holdings.Example(expected_head=partial["head"],through=preview["total"],consent=True)
    final = holdings.save_example(command)
    assert final == holdings.save_example(command) == holdings.current()
    assert holdings.current(through=10)["positions"] == partial["positions"]
    assert final["head"] == preview["head"] and final["cash"] == preview["cash"]
    assert final["positions"] == preview["positions"] and final["exceptions"]
    from research_backend.app import investment, invest_example
    from research_backend.app.markets import providers
    from unittest.mock import patch
    book,study,_ = invest_example.build()
    with patch.object(providers,"now",return_value=holdings._day_end(study.day)):
        funded = holdings.apply(holdings.Apply(portfolio="lesson",expected_head=None,consent=True,
                               event=next(iter(book.commands.values())) | {"day":study.day}))
        study = study.model_copy(update={"head":funded["head"],"benchmark":None})
        report = investment.preview(study)
        assert report["proposal"]["status"]=="NO_ACTION"
        save = investment.Save(study=study,receipt=report["receipt"],consent=True)
        stored = investment.save(save)
        assert investment.save(save)==investment.journal("lesson",stored["id"])==stored
        assert investment.journal("lesson")["items"][0]["id"]==stored["id"]
        assert holdings.current("lesson")==funded


def check_company_versions():
    """An amendment becomes usable only when received in this disposable store."""
    from datetime import UTC, datetime
    from research_backend.app.markets import company_history as history, providers

    issuer = "TEST-FILING"
    stamp = int(datetime(2026, 2, 3, 10, tzinfo=UTC).timestamp()*1000)
    original = dict(kind="FILING", key="FY25", period="2025-03-31",
                    scope="CONSOLIDATED", frequency="ANNUAL", currency="INR", unit="PAISE",
                    published="2025-05-01T09:00:00+05:30", source="https://example.org/filing",
                    values=dict(revenue=120000))

    def submit(row):
        return history.import_records(history.Batch.model_validate(
            dict(issuer_id=issuer, permitted=True, records=[row])))

    with patch.object(providers, "now", return_value=stamp):
        listing = dict(kind="LISTING", key="first", venue="NSE", symbol="TEST",
                       isin="INE000A01001", start="2025-01-01",
                       source="https://example.org/listing", published="2025-01-01T09:00:00+05:30")
        assert submit(listing)["added"] == 1
        old = submit(original)
        assert old["added"] == 1
        assert submit(original)["added"] == 0
    amended = dict(original, published="2025-06-01T09:00:00+05:30",
                   values=dict(revenue=115000), replaces=old["ids"][0])
    with patch.object(providers, "now", return_value=stamp+1000):
        new = submit(amended)
        assert new["added"] == 1
        for offset, expected in ((-1, []), (0, [120000]), (999, [120000]), (1000, [115000])):
            rows = history.history(issuer_id=issuer, day=None, at_ms=stamp+offset)["records"]
            assert [r["values"]["revenue"] for r in rows if r["kind"] == "FILING"] == expected
        chain = history.revisions(issuer_id=issuer, key="FY25", at_ms=stamp+1000)
        assert [r["id"] for r in chain["records"]] == old["ids"] + new["ids"]
        # The second amendment shares a receipt millisecond with the first.
        next_version = submit(dict(amended, values=dict(revenue=114999), replaces=new["ids"][0]))
        assert next_version["added"] == 1
        assert history.revisions(issuer, "FY25", stamp+1000, cursor=chain["cursor"]) == chain
        assert history.history(issuer)["cursor"] == next_version["ids"][0]


def check_strategy_compatibility():
    from research_backend.app import automation_template, strategy_compat, strategy_routes
    from research_backend.app.markets import daily_workspace
    example = strategy_routes.create_version(strategy_routes.validated(automation_template.starter()))
    strategy_routes.append(example["strategy_id"],1)
    daily_workspace.save_rules(daily_workspace.Rule(venue="NSE",symbol="ACME",name="Test trend",
                                                    expected=0,rules={"slow":30}))
    report = strategy_compat.compatibility(origin="SAVED")
    assert report["total"] == 3 and report["order_authority"] is False
    assert {row["state"] for row in report["items"] if row["market"]=="FX"} == {"RETIRED"}
    assert strategy_compat.compatibility(origin="SAVED",market="INDIA")["total"] == 1
    assert strategy_compat.compatibility(origin="SAVED",limit=1,offset=1)["items"] == report["items"][1:2]


def check_paper_contention():
    """Synthetic proposals compete for the last shared funds on the migrated store."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime
    from threading import Barrier

    from research_backend.app import paper_ledger
    from research_backend.app.markets import eligibility, instrument_registry, providers

    stamp = int(datetime(2026, 2, 3, 10, tzinfo=UTC).timestamp()*1000)
    with patch.object(providers, "now", return_value=stamp):
        instruments = [
            dict(venue="FX", symbol=pair, provider="MT5", provider_symbol=pair + ".demo",
                 tick_size=1, lot_size=100000, quantity_step=1000, order_types=["MARKET"],
                 settlement="FX_SPOT", fx_schedule="NEW_YORK_17", permitted_use="PAPER",
                 publication_delay_ms=0)
            for pair in ("EURUSD", "GBPUSD")
        ]
        registry = instrument_registry.register(instrument_registry.Registration(
            day="2026-02-03", instruments=instruments))
        paper_ledger.create(paper_ledger.Account(portfolio="pg", currency="USD",
                                                capital=150000, risk_limit=10000))
        proposals = []
        for entry in registry["instruments"]:
            quote = eligibility.Quote(**{k: entry[k] for k in (
                "identity", "provider", "provider_symbol", "mapping_version")},
                observed_ms=stamp, received_ms=stamp, bid=99999, ask=100000, transport="CONNECTED")
            proposals.append(paper_ledger.Proposal(
                registry_id=registry["id"], quote=quote, side="BUY", quantity=1000, stop=99000,
                target=102000, fee_per_side=10, slippage=0, expires_ms=stamp+60000))
        ready = Barrier(2, timeout=15)
        commands = ("first", "second")

        def contend(i):
            ready.wait()
            return paper_ledger.reserve("pg", commands[i], proposals[i])

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(contend, range(2)))
        assert sorted(row["status"] for row in results) == ["REJECTED", "RESERVED"]
        assert next(r for r in results if r["status"] == "REJECTED")["reason"] == "CAPITAL_LIMIT"
        ledger = paper_ledger.snapshot("pg")
        assert ledger["cash"] == 150000
        assert ledger["capital_held"] == 100011 and ledger["risk_held"] == 1020
        assert ledger["revision"] == 3 and len(ledger["pending"]) == 1
        for command, proposal, result in zip(commands, proposals, results):
            assert paper_ledger.reserve("pg", command, proposal) == result
        assert paper_ledger.snapshot("pg") == paper_ledger.audit("pg") == ledger

        # Exercise a disconnected desktop without invoking any actual channel.
        from research_backend.app import event_store as events
        before = events.page()["latest"]
        settings = events.get_preferences()
        events.save_preferences(events.Preferences(revision=settings["revision"],desktop=True))
        i = next(i for i,row in enumerate(results) if row["status"]=="RESERVED")
        execution = paper_ledger.Fill(reservation=results[i]["reservation"], action="ENTRY",
            fill_id="pg-fill",quantity=1000,price=100000,fee=10,
            quote=proposals[i].quote.model_copy(update=dict(observed_ms=stamp+1,received_ms=stamp+1)))
        with patch.object(providers,"now",return_value=stamp+1):
            entry = paper_ledger.fill("pg","pg-enter",execution)
            assert entry["status"] == "OPEN"
            job = events.claim("DESKTOP")
            assert job["event"]["key"] == entry["receipt"] and events.valid("DESKTOP",job["token"])
            rejected = events.complete("DESKTOP",job["token"],False,"DELIVERY_FAILED")
            assert rejected["state"] == "RETRY"
            assert paper_ledger.fill("pg","pg-enter",execution) == entry
            assert events.page(after=before)["latest"] == before + 1
        with patch.object(providers,"now",return_value=stamp+6001):
            retry = events.claim("DESKTOP")
            assert retry["id"] == job["id"] and retry["token"] != job["token"]
            assert events.complete("DESKTOP",retry["token"],True)["state"] == "DELIVERED"
            assert events.page(after=before,through=before)["items"] == []
            assert paper_ledger.audit("pg")["cash"] == 149990
            check_lesson_history(entry["receipt"])


def check_lesson_history(receipt):
    from research_backend.app import method_catalog, method_notes

    method = "paper.reservations.v1"
    lesson = method_catalog.lesson(method,event_key=receipt)
    command = method_notes.Note(method_id=method,method_revision=lesson["revision"],event_key=receipt,
                                text="Synthetic exercise on capital holds",tags=["sizing"])
    first = method_notes.save(command)
    second = method_notes.save(command.model_copy(update={
        "expected_id":first["id"],"text":"Review spread impact as well"}))
    assert method_notes.save(command) == first
    assert method_notes.reopen(first["id"])["lesson"] == lesson
    assert second["previous_id"] == first["id"] and second["event"]["key"] == receipt
    first_page = method_notes.history(method,receipt,limit=1)
    assert first_page["items"][0]["id"] == second["id"]
    assert method_notes.history(method,receipt,before=first_page["next"])["items"][0]["id"] == first["id"]
    from research_backend.app import practice
    sample = practice.sample("fx","B",0,True)
    decision = practice.sample("fx","B",sample["decision_step"],True)
    answer = practice.Response(command_id="8"*32,case="fx",variant="B",revision=decision["revision"],
                               step=decision["step"],choice=decision["choices"][0],confidence=50,
                               reasoning="Synthetic learner receipt")
    result = practice.submit(answer)
    assert practice.submit(answer) == result
    assert "answer" not in practice.rewind(result["id"],0)["frame"]
    assert practice.history()["items"][0]["id"]==result["id"]


def exercise(root, database, credentials):
    from research_backend.app import db, broker_heartbeat, quote_recording
    from tradeforge.pg_research import Research
    from scripts import postgres_cutover
    from scripts.verify_postgres import must_fail

    paths = {"research": root / "research/tradeforge.sqlite3", "catalog": root / "database/trading.sqlite3",
             "cache": root / "midnight-cache.sqlite3"}
    if not database.startswith("restore_") or any(path.exists() for path in paths.values()):
        raise ValueError("Disposable database and empty profile required")
    paths["research"].parent.mkdir()
    with closing(sqlite3.connect(paths["research"])) as source:
        source.row_factory = sqlite3.Row
        db.initialize_sqlite(source)
    open_database(root).dispose()
    cache = AuditCache(root, "test")
    cache.put("verified", {"n": 1})
    with ExitStack() as stack:
        def profile(role="app"):
            return dict(credentials(role),database=database)
        for module in (postgres, postgres_migrate):
            stack.enter_context(patch.object(module,"settings",profile))
        postgres_migrate.migrate(root, paths["cache"])
        private = root / "config"
        private.mkdir()
        stack.enter_context(patch.object(postgres_cutover, "vault", lambda: private))
        stack.enter_context(patch.object(postgres, "active",
            lambda path, schema: postgres.bound_store(Path(path).resolve(), schema, private)))
        with TemporaryDirectory() as recovery:
            postgres_cutover.reconcile(paths, Path(recovery), True)
            from scripts.forex_backup import verify
            backup, = (p for p in Path(recovery).iterdir() if p.is_dir())
            verify(backup)
        for schema, path in paths.items():
            assert postgres.active(path, schema)
        stack.enter_context(patch.object(postgres,"wake"))
        stack.enter_context(patch.object(db,"DATABASE",paths["research"]))
        stack.enter_context(patch("tradeforge.pg_research.POOL",NullPool(lambda:postgres.open_pg("research"))))
        db.initialize()
        check_segment_recovery()
        check_schedule_handoff()
        with closing(Research(paths["research"])) as conn:
            assert conn.pg.execute("SELECT current_database()").fetchone()[0] == database
            conn.execute("BEGIN IMMEDIATE")
            must_fail(sqlite3.IntegrityError,lambda:conn.execute("INSERT INTO trades(id) VALUES(?)",("incomplete",)))
            must_fail(sqlite3.OperationalError,conn.commit)
        registry_id = check_instrument_receipts()
        check_strategy_compatibility()
        check_paper_contention()
        check_company_versions()
        check_holdings()
        from scripts.paper_example import check_bridge
        check_bridge()
        assert AuditCache(root,"test").get("verified") == {"n":1}
        symbols = ["GBPUSD","AUDUSD"]
        stamp = quote_recording.now_ms()
        broker_heartbeat.record({s:dict(symbol=s,observed_ms=stamp,feed_id="test",connection="CONNECTED",
                                         quote_ms=stamp,reason=None) for s in symbols})
        assert db.one("SELECT count(*) AS n FROM broker_heartbeats")["n"] == 2
        key = quote_recording.claim(quote_recording.RecordingConfig(symbols=symbols))
        samples = [dict(symbol=s,received_utc_ms=stamp,broker_ms=stamp,market_utc_ms=stamp,
                        bid=1.25,ask=1.26,quality="CURRENT") for s in symbols]
        assert quote_recording.append_batch(key,"test",samples,0,False)
        assert db.rows("SELECT symbol FROM quote_samples ORDER BY sequence") == [{"symbol":s} for s in symbols]
        quote_recording.finish(key,"STOPPED")
        engine = open_database(root)
        stack.callback(engine.dispose)
        catalog = Catalog(root, engine)

        def publish():
            return catalog.ingest(Simulator(),"EURUSD",Timeframe.M15,1763942400,1764028800)

        def interrupt_commit(connection):
            raise RuntimeError("Injected failure before catalog commit")

        event.listen(engine, "commit", interrupt_commit)
        must_fail(RuntimeError, publish)
        event.remove(engine, "commit", interrupt_commit)
        assert not catalog.list() and not db.rows("SELECT * FROM partition_publications_v1")
        assert publish() == publish()
        assert len(catalog.list()) == len(db.rows("SELECT * FROM partition_publications_v1")) == 1
        output = root / "rollback.sqlite3"
        with postgres.open_pg("research","reader") as pg, pg.transaction():
            export_store(pg,"research",output)
        with closing(sqlite3.connect(output)) as copy:
            from research_backend.app.markets import instrument_registry
            assert instrument_registry.current_id(copy, "2026-02-02") == registry_id
            assert copy.execute("SELECT count(*) FROM quote_samples").fetchone()==(2,)
            assert copy.execute("SELECT count(*) FROM partition_publications_v1").fetchone()==(1,)
        print("First publication, rollback, idempotent retry, heartbeat, recording and export passed")


def main():
    # The workflow starts a private Unix-socket-only test instance as the runner.
    socket = Path(os.environ["RUNNER_TEMP"]) / "pg-test"
    if not (socket / "postmaster.pid").is_file():
        raise RuntimeError("Missing disposable cluster")
    native = psycopg.connect
    database = "restore_" + uuid4().hex[:12]
    with native(host=str(socket), dbname="postgres", autocommit=True) as admin:
        if Path(admin.execute("SHOW data_directory").fetchone()[0]).resolve()!=socket.resolve():
            raise RuntimeError("Wrong cluster")
        for role in ("tf_app","tf_reader","tf_migration"):
            admin.execute(f"CREATE ROLE {role} LOGIN")
        admin.execute("ALTER ROLE tf_reader SET default_transaction_read_only=on")
        admin.execute(f"CREATE DATABASE {database} OWNER tf_migration TEMPLATE template0 LC_COLLATE 'C' LC_CTYPE 'C'")
    def local(**kwargs):
        return native(host=str(socket),user=kwargs["user"],dbname=database,autocommit=True)
    with TemporaryDirectory() as tmp, patch.object(psycopg,"connect",local):
        exercise(Path(tmp), database, lambda role:dict(instance="test",password=""))


if __name__ == "__main__":
    main()
