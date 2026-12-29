"""Synthetic native ledger effects and unmodified checkpoint layouts for both FX families."""
import json
from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from research_backend.app import paper_ledger as ledger
from research_backend.app.paper_budget import Account
from research_backend.app.replay import legacy

INSTRUMENT = "a"*64
ACCOUNT = Account(portfolio="test", currency="USD", capital=100_000, risk_limit=5000).model_dump()
ITEM = dict(identity=INSTRUMENT, mapping_version="c"*64, provider="MT5", provider_symbol="EURUSD",
            currency="USD", symbol="EURUSD", venue="FX", quantity_step=1000, tick_size=1,
            order_types=["MARKET"], scale=100_000, calendar=dict(segments=[[0, 60_000]], session_id="s"))


def quote(at, bid=1000):
    return dict({k: ITEM[k] for k in ("identity", "mapping_version", "provider", "provider_symbol")},
                bid=bid, ask=bid+2, observed_ms=at-1, received_ms=at, transport="CONNECTED")


def _post(book, version, action, data, at, status, evidence=None):
    evidence = evidence or {}
    state, result = ledger._effect(book["state"], action, data, at, evidence)
    assert result["status"] == status
    record = dict(action=action, data=data, at=at, result=result)
    if version == 3:
        record.update(evidence=evidence)
        if action == "RESERVE":
            record["setup_id"] = "setup"
    book["state"] = state
    book["actions"].append(record)
    book["events"].append(dict(at=at, symbol="EURUSD", status=status, reason=None))


def _checkpoints(version):
    session = dict(run="synthetic", version=version, started_ms=0, updated_ms=400, end_ms=60000,
                   status="DRAINING", ready=0, closes={}, diagnostic_only=True, order_authority=False,
                   config=dict(account=ACCOUNT), reviews={}, books={})
    if version == 3:
        session.update(research=dict(model=dict(status="INSUFFICIENT_HISTORY")))
    for arm in ("ABCDEF" if version == 2 else "ABCDEFGHIJKL"):
        state = ledger._initial(dict(ACCOUNT, portfolio="fx_comparison_"+arm), 0)
        rid = "b"*64
        slot = dict(definition=dict(symbol="EURUSD"), reservation=rid, target=1303)
        book = dict(state=state, actions=[], events=[], counters={}, decisions={}, slots={INSTRUMENT: slot},
                    results={}, worst_drawdown=0, peak=0)
        order = dict(side="BUY", quote=quote(100), quantity=1000, registry_id="d"*64,
                     fee_per_side=4, stop=903, target=1303, slippage=1, expires_ms=30000)
        _post(book, version, "RESERVE", order, 100, "RESERVED", dict(reservation=rid, item=ITEM))
        if arm != "B":
            fill = dict(reservation=rid, action="ENTRY", quote=quote(390), quantity=1000,
                        price=1003, fee=4, fill_id="entry")
            _post(book, version, "FILL", fill, 390, "OPEN")
        session["books"][arm] = book
    original = deepcopy(session)
    session.update(status="STOPPED", updated_ms=600)
    for arm, book in session["books"].items():
        if arm == "B":
            _post(book, version, "CANCEL", dict(reservation=rid), 500, "CANCELLED")
        else:
            _post(book, version, "UNPRICE", dict(reservation=rid), 500, "UNPRICED")
            bid = 903 + ord(arm) - ord("A")
            exit_fill = dict(reservation=rid, action="EXIT", quote=quote(600, bid), quantity=1000,
                             price=bid-1, fee=4, fill_id="exit")
            _post(book, version, "FILL", exit_fill, 600, "CLOSED")
        book["slots"][INSTRUMENT]["reservation"] = None
    return original, session


def encode(obj):
    return json.dumps(obj, indent=1).encode()


@pytest.fixture
def checkpoints():
    pairs = {"Original": _checkpoints(2), "V3": _checkpoints(3)}
    return tuple({family: encode(pair[i]) for family, pair in pairs.items()} for i in range(2))


def test_old_and_new_readers_preserve_native_histories_and_rollback(checkpoints, tmp_path):
    draining, data = checkpoints
    target = tmp_path / "rehearsal"
    proof = legacy.rehearse(data, target, draining=draining)
    assert proof.stages == ("draining", "backup", "export", "restore", "rollback")
    assert len(proof.books) == len({b.identity for b in proof.books}) == 18
    assert proof.books[0].origin_name == proof.books[6].origin_name
    assert proof.books[0].identity != proof.books[6].identity
    with pytest.raises(FrozenInstanceError):
        proof.books[0].identity.legacy_id = "Z"
    for book in proof.books:
        cancelled = book.identity.legacy_id == "B"
        assert book.net_cents == (0 if cancelled else -109+ord(book.identity.legacy_id)-65)
        assert book.cash_cents == ACCOUNT["capital"] + book.net_cents
        assert book.closed == book.fills == int(not cancelled)
        assert book.attempts == 1 and not (book.pending or book.opened or book.unsettled)
    for stage in proof.stages:
        for family, original in (draining if stage == "draining" else data).items():
            assert (target / stage / family / "book.json").read_bytes() == original
    assert legacy.rehearse(data, tmp_path / "repeat").digest == proof.digest
    with pytest.raises(FileExistsError):
        legacy.rehearse(data, target)


def test_refuse_unresolved_or_fabricated_drain(checkpoints, tmp_path):
    active, stopped = checkpoints
    with pytest.raises(ValueError, match="drained"):
        legacy.rehearse(active, tmp_path / "unresolved")
    for family in active:
        previous = legacy.read(family, active[family])
        assert not previous.drained and previous.books[1].pending and previous.books[0].opened
        rewritten = json.loads(stopped[family])
        rewritten["books"]["A"]["events"][0]["reason"] = "edited"
        with pytest.raises(ValueError, match="history"):
            legacy.verify_drain(previous, legacy.read(family, encode(rewritten)))
        altered = json.loads(stopped[family])
        altered["run"] = "other"
        with pytest.raises(ValueError, match="origin"):
            legacy.verify_drain(previous, legacy.read(family, encode(altered)))


@pytest.mark.parametrize("change", [
    lambda s: s.update(order_authority=True),
    lambda s: s.update(version=4),
    lambda s: s["books"].pop("B"),
    lambda s: s["books"]["A"]["state"].update(cash=1),
    lambda s: s["books"]["A"]["state"].update(risk_held=None),
    lambda s: s["books"]["A"]["state"]["episodes"].clear(),
    lambda s: s["books"]["A"]["actions"][-1]["result"].update(cash_delta=0),
    lambda s: s["books"]["A"]["actions"][-1]["data"].update(price=1),
    lambda s: s["books"]["A"]["state"]["account"].update(portfolio="other"),
])
def test_missing_or_damaged_receipts_block_restore(change, checkpoints):
    for family, data in checkpoints[1].items():
        changed = json.loads(data)
        change(changed)
        with pytest.raises(ValueError):
            legacy.read(family, encode(changed))


def test_restore_rejects_mixed_export(checkpoints, tmp_path, monkeypatch):
    _, data = checkpoints
    root = tmp_path / "run"
    original_copy = legacy._copy

    def corrupt_after_export(destination, *args):
        original_copy(destination, *args)
        if destination.name == "export":
            (destination / "V3" / "book.json").write_bytes(data["Original"])

    monkeypatch.setattr(legacy, "_copy", corrupt_after_export)
    with pytest.raises(ValueError, match="mixed"):
        legacy.rehearse(data, root)
    assert (root / "backup" / "V3" / "book.json").read_bytes() == data["V3"]


def test_overnight_reexecutes_archived_evidence(checkpoints, tmp_path):
    _, data = checkpoints
    changed = json.loads(data["V3"])
    changed["books"]["A"]["actions"][0]["evidence"]["blocked"] = "INVALID"
    with pytest.raises(ValueError, match="Receipt mismatch"):
        legacy.rehearse({**data, "V3": encode(changed)}, tmp_path / "candidate")
