"""Regression coverage for cross-feed evidence, irreversible paper routing and verified ingestion."""
from copy import deepcopy
from datetime import date, datetime, UTC, timedelta
from hashlib import sha256
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_backend.app import midnight_monitor as m
from research_backend.app.midnight_monitor_api import router
from research_backend.app.midnight_market import stamp
from scripts import midnight_monitor as study
from scripts.midnight_learning import canonical

DAY = date(2024, 8, 7)
BROKER = "brokers-mt5"


def ticket(r=1, **kwargs):
    result = dict(case="id", decision=stamp(DAY, 3), side="long", pattern="retest",
                  filled=True, state="closed", reason="TARGET", net_r=r)
    return {**result, **kwargs}


def session(i=0, control=(), candidate=()):
    groups = {name: list(control) for name in m.POLICIES}
    groups["confirmed"] = list(candidate)
    return dict(day=str(DAY + timedelta(days=i)), symbol="GBPUSD", complete=True, orders=groups)


def test_peer_fill_never_changes_local_execution():
    own = session(control=[ticket(-1)])
    peer = session(control=[ticket(None, state="unfilled", filled=False, case="exness")])
    accepted = m.confirm(BROKER, own, {"exness": peer})["orders"]["confirmed"]
    assert accepted == [dict(ticket(-1), peers=["exness"])]
    peer["orders"]["control"][0]["net_r"] = 2
    assert m.confirm(BROKER, own, {"exness": peer})["orders"]["confirmed"] == accepted
    assert not own["orders"]["confirmed"]


@pytest.mark.parametrize("change", [dict(side="short"), dict(pattern="pivot_retest"),
                                    dict(decision=stamp(DAY, 3) + 180)])
def test_inexact_votes_do_not_count(change):
    own = session(control=[ticket()])
    peer = session(control=[ticket(**change)])
    assert not m.confirm(BROKER, own, {"exness": peer})["orders"]["confirmed"]


def test_missing_self_wrong_or_vetoed_peer():
    own = session(control=[ticket()])
    for peers in ({}, {BROKER: own}, {"exness": session(1)}, {"exness": dict(own, symbol="AUDUSD")}):
        with pytest.raises(ValueError):
            m.confirm(BROKER, own, peers)
    peer = deepcopy(own)
    peer["orders"]["regime"] = []
    assert not m.confirm(BROKER, own, {"exness": peer})["orders"]["confirmed"]
    assert not m.confirm(BROKER, peer, {"exness": own})["orders"]["confirmed"]
    assert not m.confirm(BROKER, session(), {"exness": own})["orders"]["confirmed"]


def test_fixed_dukascopy_peers_count_one_order():
    own = session(control=[ticket()])
    peers = {b: own for b in m.PEERS["dukascopy"]}
    assert len(m.confirm("dukascopy", own, peers)["orders"]["confirmed"]) == 1


def test_drawdown_switches_next_day_and_stays_latched():
    rows = [session(i, [ticket(1)], [ticket(-1)]) for i in range(3)]
    rows.extend([session(3, [ticket(-1)], [ticket(5)]), session(4, [ticket(1)], [ticket(5)])])
    result = m.evaluate(rows)
    assert [t["route"] for t in result["ledger"]] == ["confirmed"] * 3 + ["control"] * 2
    assert result["stops"]["confirmed"] == dict(day=rows[2]["day"], reason="Drawdown limit")
    assert result["scores"]["paper"]["net"] == -3
    assert result["scores"]["confirmed"]["net"] == 7
    assert m.evaluate([])["next_policy"] == "confirmed"


def test_deficit_requires_five_distinct_days_and_rejects_replays():
    rows = [session(i, [ticket(1), ticket(1)]) for i in range(5)]
    assert m.evaluate(rows[:4])["next_policy"] == "confirmed"
    assert m.evaluate(rows)["stops"]["confirmed"]["reason"] == "Control deficit"
    with pytest.raises(ValueError):
        m.evaluate([rows[0], rows[0]])
    with pytest.raises(ValueError):
        m.evaluate(rows[::-1])


def test_unfilled_is_not_loss_and_unresolved_halts():
    missing = ticket(None, state="unfilled", reason="STALE_QUOTE", filled=False)
    pending = ticket(None, state="unresolved", reason="QUOTE_GAP")
    result = m.evaluate([session(candidate=[missing, pending])])
    assert result["scores"]["paper"]["stale"] == 1
    assert result["scores"]["paper"]["win_pct"] is None
    assert result["next_policy"] == "control"


def test_manual_review_cannot_promote():
    rows = [session(i, [ticket(1)], [ticket(2)]) for i in range(m.REVIEW_DAYS)]
    assert m.evaluate(rows[:-1])["review"] == []
    assert m.evaluate(rows)["review"] == ["confirmed"]


def test_publish_never_replaces_a_receipt(tmp_path):
    path = tmp_path / "a" / "b.json"
    study.publish(path, {"v": 1})
    with pytest.raises(FileExistsError):
        study.publish(path, {"v": 2})
    assert json.loads(path.read_bytes()) == {"v": 1}


def test_forward_publication_verifies_all_sources_and_pairs(tmp_path, monkeypatch):
    roots = [tmp_path / name for name in study.STUDIES]
    feeds = {b: dict(run=b, end="2024-08-06") for b in m.PEERS}
    common = dict(first_session=str(DAY), registered="2024-08-06T20:00:00+00:00", feeds=feeds)
    docs = [dict(common, candidate=name) for name in study.STUDIES]
    doc = dict(common, sources=docs)
    monkeypatch.setattr(study, "checked", lambda *_: doc)
    monkeypatch.setattr("research_backend.app.midnight_history.comparison_feed", lambda a: a["feed"])
    root = tmp_path / "paper"

    def write(broker):
        manifest = roots[0] / "captures" / broker / "batch/ticks/manifest.json"
        manifest.parent.mkdir(parents=True)
        hashes = {}
        for p in study.PAIRS:
            partition = manifest.parent / f"{p}.parquet"
            partition.write_bytes(p.encode())
            hashes[p] = study.digest(partition)
        study.publish(manifest, dict(feed=study.FEEDS[broker], partitions=[
            dict(symbol=p, day=str(DAY), file=f"{p}.parquet", sha256=hashes[p]) for p in study.PAIRS]))
        capture = None
        for folder, source in zip(roots, docs, strict=True):
            path = folder / "prospective" / broker / f"{DAY}.json"
            sessions = [dict(day=str(DAY), symbol=p, complete=True, run=broker, partition=hashes[p],
                             cases=[], execution=[], forward=[], continuation=[]) for p in study.PAIRS]
            study.publish(path, dict(broker=broker, sessions=sessions, day=str(DAY),
                          previous=sha256(canonical(source).encode()).hexdigest(),
                          quotes=study.digest(manifest), capture=capture, scored=datetime.now(UTC).isoformat()))
            if capture is None:
                capture = study.digest(path)

    write(BROKER)
    study.synchronize(root, roots, doc, BROKER)
    assert not root.exists()
    write("exness")
    ticks = roots[0] / "captures/exness/batch/ticks/AUDUSD.parquet"
    original = ticks.read_bytes()
    ticks.write_bytes(b"changed")
    with pytest.raises(ValueError, match="partition"):
        study.synchronize(root, roots, doc, BROKER)
    ticks.write_bytes(original)
    for _ in range(2):
        study.synchronize(root, roots, doc, BROKER)
    for pair in study.PAIRS:
        report = study.performance(root, roots, BROKER, pair, "prospective")
        assert report["sessions"] == 1 and report["live_execution"] is False
        assert report["next_session"] == "2024-08-08"
    last = roots[1] / "prospective" / "exness" / f"{DAY}.json"
    last.write_bytes(last.read_bytes() + b" ")
    with pytest.raises(ValueError, match="differ"):
        study.synchronize(root, roots, doc, BROKER)


def test_monitor_is_read_only_and_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADEFORGE_MONITOR_STUDY", str(tmp_path))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    url = "/api/midnight-monitor/performance?broker=exness&symbol=GBPUSD"
    assert client.get(url).status_code == 409
    assert client.get(url + "&scope=live").status_code == 422
    assert client.post(url).status_code == 405


def proposed(i, risk=40, r=-1, **kwargs):
    return dict(ticket(r, **kwargs), day=str(DAY + timedelta(days=i)), risk_usd=risk)


def portfolios(aud, gbp=()):
    return {p: dict(ledger=orders, scope="historical", broker=BROKER, last=str(DAY), sessions=10)
            for p, orders in zip(study.PAIRS, (aud, gbp), strict=True)}


def test_one_usd_slot_reserved_even_when_unfilled():
    from research_backend.app.midnight_portfolio import book
    a = proposed(0, r=None, state="unfilled", filled=False)
    b = proposed(0, r=2)
    result = book(portfolios([a], [b]))
    assert result["equity_usd"] == 10000 and result["accepted"] == 1
    assert result["ledger"][1]["blocked"] == "USD slot reserved"
    assert result["ledger"][1]["pnl_usd"] is None


def test_portfolio_does_not_resize_or_restore_losses_after_a_win():
    from research_backend.app.midnight_portfolio import book
    result = book(portfolios([proposed(0, 50), proposed(1, 50), proposed(2, 49), proposed(5, 49)]))
    assert result["ledger"][1]["blocked"] == "Equity risk limit"
    assert result["accepted"] == 3
    result = book(portfolios([proposed(0, 40, -2), proposed(1, 10, 2), proposed(2), proposed(5)]))
    assert result["ledger"][2]["blocked"] == "Weekly loss budget"
    assert result["ledger"][3]["blocked"] is None


def test_portfolio_caps_and_duplicate_guard():
    from research_backend.app.midnight_portfolio import book
    for rows in ([proposed(0, 51)], [proposed(0), proposed(0)]):
        with pytest.raises(ValueError):
            book(portfolios(rows))
    result = book(portfolios([proposed(0, r=-6), proposed(7)]))
    assert result["equity_usd"] == 9760
    assert result["ledger"][1]["blocked"] == "Maximum drawdown"
    result = book(portfolios([proposed(0, r=None, state="unresolved"), proposed(1)]))
    assert result["ledger"][1]["blocked"] == "Unresolved exposure"


def test_paper_stop_is_latched_and_retains_prior_receipts(tmp_path, monkeypatch):
    from scripts import midnight_paper as paper
    doc = dict(registered="2024-08-01T12:00:00+00:00", first_session=str(DAY))
    study.publish(tmp_path / "registration.json", doc)
    study.publish(tmp_path / "paper/registration.json", dict(**paper.identity(tmp_path), registered=doc["registered"]))
    rows = portfolios([proposed(0)])
    for row in rows.values():
        row.update(first_session=str(DAY), last=str(DAY), sessions=1)
    monkeypatch.setattr(study, "performance", lambda a, b, c, pair, d: rows[pair])
    directory = tmp_path / "prospective" / BROKER
    study.publish(directory / f"{DAY}.json", {})
    call = lambda: paper.portfolio(tmp_path, [], BROKER, "prospective", publish=True)
    assert call()["accepted"] == 1
    paper.stop(tmp_path)
    for row in rows.values():
        row.update(last=str(DAY + timedelta(days=1)), sessions=2)
    rows["AUDUSD"]["ledger"].append(proposed(1))
    study.publish(directory / f"{DAY + timedelta(days=1)}.json", {})
    assert call()["accepted"] == 1 and call()["halt"] == "Emergency stop"
    with pytest.raises(FileExistsError):
        paper.stop(tmp_path)
    (directory / f"{DAY}.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="drift"):
        call()


def test_worker_never_fetches_by_default_and_isolates_broker_failure(monkeypatch, tmp_path):
    from scripts import midnight_monitor_worker as worker
    roots = [tmp_path / name for name in study.STUDIES]
    doc = dict(sources=[{}] * 3)
    monkeypatch.setattr(worker, "checked", lambda *args: doc)
    monkeypatch.setattr(worker, "next_day", lambda *args: (DAY, "prior"))
    monkeypatch.setattr(worker, "acquire", lambda *args: pytest.fail("Unexpected network call"))
    monitored = []
    def sync(root, roots, doc, broker):
        if broker == BROKER:
            raise ValueError("Drift")
    monkeypatch.setattr(worker, "synchronize", sync)
    monkeypatch.setattr(worker, "portfolio", lambda root, roots, b, *a, **kw: monitored.append(b))
    status = worker.process(tmp_path, roots)
    assert "failed" in status[BROKER] and monitored == ["exness", "dukascopy"]
