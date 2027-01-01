"""No service. Freeze an independent observer's rows and replay detached media."""

import json
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from psycopg.pq import TransactionStatus

from tradeforge import recovery_witness as witness
from tradeforge import storage_profiles as store


def encode(value):
    return store.canonical(value).encode()


@pytest.fixture
def boundary(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    source = store.Profile("INDIA", uuid4(), "123", root / "source", root / "media")
    target = replace(source, cluster="456", data=root / "target", backup=root / "new-media")
    directory = root / "outside"
    for path in (source.data, source.backup, directory):
        path.mkdir()
    rows = {name: [] for name in store.TABLES}
    # The UUID sort order is deliberately different from receipt order.
    for index, position in enumerate((3, 1, 2), 1):
        delivery = str(UUID(int=index))
        notice = dict(origin="issuer", id="other" if position == 3 else "withdrawn", version="v1")
        rows["observation"].append(
            dict(
                delivery=delivery,
                source="fixture",
                venue="NSE",
                observed_ms=30,
                interval_start=10,
                interval_end=20,
                payload={"format": "news.v1", "notices": [notice]},
                rights_epoch=2,
                position=position,
            )
        )
        rows["coverage_page"].append(dict(delivery=delivery, page=1, expected=1))
        rows["outbox"].append(
            dict(delivery=delivery, generation=3, rights_epoch=2, invalidated=True, processed_ms=None)
        )
    image = dict(profile=str(source.profile), market="INDIA", tables=rows, position=3)
    observer = Mock(autocommit=True)
    observer.transaction.return_value = nullcontext()
    observer.info.transaction_status = TransactionStatus.IDLE
    observer.execute.return_value.fetchone.return_value = (4, 3, 2)
    monkeypatch.setattr(store, "check_instance", Mock())
    monkeypatch.setattr(store, "export_rows", Mock(return_value=image))
    write = Mock()
    monkeypatch.setattr(store, "_restore_rows", write)
    base, tail = witness.split(image, 1)

    def capture(**changes):
        controls = dict(position=1, stop_revision=9, retention_revision=2, removed=frozenset({UUID(int=2)}))
        return witness.capture(observer, source, directory, **(controls | changes))

    return SimpleNamespace(
        image=image,
        source=source,
        target=target,
        observer=observer,
        write=write,
        capture=capture,
        directory=directory,
        base=encode(base),
        tail=encode(tail),
    )


def test_fenced_receipt_survives_loss_without_disclosing_or_reinstating_originals(boundary):
    item = boundary
    pin = item.capture()
    with pytest.raises(FileExistsError):
        item.capture(removed=frozenset())
    assert b"withdrawn" not in pin.path.read_bytes()
    order = pin.authority("INDIA", item.source.profile)
    assert order.checkpoint == store.Checkpoint(
        "INDIA", item.source.profile, 4, 3, 2, 9, store.receipt_digest(item.image)
    )
    assert order.retention_revision == 2 and order.removed == {UUID(int=2)}
    with pytest.raises(PermissionError, match="still present"):
        witness.restore(item.observer, item.target, pin, item.base, item.tail)
    item.write.assert_not_called()
    item.source.data.rmdir()
    item.source.backup.rmdir()
    result = witness.restore(item.observer, item.target, pin, item.base, item.tail)
    item.write.assert_called_once()
    restored = item.write.call_args.args[-1]
    assert result == store.receipt_digest(restored)
    assert b"withdrawn" not in encode(restored)
    payloads = {row["position"]: row["payload"] for row in restored["tables"]["observation"]}
    assert payloads[1] == payloads[2] == {"removed": True}
    assert payloads[3]["notices"][0]["id"] == "other"
    assert all(r["invalidated"] for r in restored["tables"]["outbox"])


@pytest.mark.parametrize("part", ["base", "tail", "missing", "wrong-prefix", "substitution"])
def test_even_equivalent_or_self_certified_bytes_are_rejected(boundary, part):
    pin = boundary.capture()
    base, tail = boundary.base, boundary.tail
    if part == "base":
        base += b" "
    elif part == "tail":
        tail += b"\n"
    elif part == "missing":
        tail = b"{}"
    elif part == "wrong-prefix":
        base, tail = map(encode, witness.split(boundary.image, 2))
    else:
        tail = tail.replace(b"withdrawn", b"changed")
        forged = dict(json.loads(pin.path.read_bytes()), tail_digest=store.receipt_digest(json.loads(tail)))
        pin.path.write_bytes(encode(forged))
    with pytest.raises((PermissionError, ValueError)):
        pin.verify(base, tail)
    boundary.write.assert_not_called()


@pytest.mark.parametrize("field", ["stop_revision", "retention_revision", "rights", "generation", "removed", None])
def test_missing_changed_or_rolled_back_register_blocks_restore(boundary, field):
    pin = boundary.capture()
    boundary.source.data.rmdir()
    if field:
        receipt = json.loads(pin.path.read_bytes())
        receipt[field] = [] if field == "removed" else receipt[field] - 1
        pin.path.write_bytes(encode(receipt))
    else:
        pin.path.unlink()
    with pytest.raises((PermissionError, FileNotFoundError)):
        witness.restore(boundary.observer, boundary.target, pin, boundary.base, boundary.tail)
    boundary.write.assert_not_called()


def test_pin_is_rechecked_inside_restore_transaction(boundary):
    pin = boundary.capture()
    boundary.source.data.rmdir()
    boundary.write.side_effect = lambda *_: pin.path.write_bytes(b"{}")
    with pytest.raises(PermissionError):
        witness.restore(boundary.observer, boundary.target, pin, boundary.base, boundary.tail)
    boundary.write.assert_called_once()


def test_cannot_witness_an_active_writer_uncommitted_session_or_unfenced_outbox(boundary):
    observer = boundary.observer
    observer.info.transaction_status = TransactionStatus.INTRANS
    with pytest.raises(PermissionError):
        boundary.capture()
    observer.execute.assert_not_called()
    observer.info.transaction_status = TransactionStatus.IDLE
    observer.execute.return_value.fetchone.return_value = None
    with pytest.raises(PermissionError):
        boundary.capture()
    observer.execute.return_value.fetchone.return_value = (4, 2, 2)
    with pytest.raises(ValueError):
        boundary.capture()
    observer.execute.return_value.fetchone.return_value = (4, 3, 2)
    boundary.image["tables"]["outbox"][0]["invalidated"] = False
    with pytest.raises(ValueError):
        boundary.capture()
    assert not list(boundary.directory.iterdir())


def test_witness_must_be_disjoint_and_scoped(boundary):
    source = boundary.source
    for root in (source.data, source.backup, source.data.parent):
        with pytest.raises(ValueError):
            witness.capture(
                boundary.observer,
                source,
                root,
                position=1,
                removed=frozenset(),
                stop_revision=9,
                retention_revision=2,
            )
    pin = boundary.capture()
    with pytest.raises(PermissionError):
        pin.authority("FX", source.profile)
    with pytest.raises(PermissionError):
        pin.authority("INDIA", uuid4())
    source.data.rmdir()
    for change in (
        dict(cluster=source.cluster),
        dict(market="FX"),
        dict(profile=uuid4()),
        dict(data=source.data),
        dict(backup=pin.directory),
    ):
        target = replace(boundary.target, **change)
        with pytest.raises((PermissionError, ValueError)):
            witness.restore(boundary.observer, target, pin, boundary.base, boundary.tail)
    boundary.write.assert_not_called()
