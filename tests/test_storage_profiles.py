from dataclasses import replace
from uuid import uuid4

import pytest

from tradeforge import storage_profiles as store


def test_independent_storage(tmp_path):
    root = tmp_path.resolve()
    left = store.Profile("INDIA", uuid4(), "10", root / "in", root / "backup-in")
    right = store.Profile("FX", uuid4(), "11", root / "fx", root / "backup-fx")
    store.validate_pair(left, right)
    for change in (
        {"data": left.backup / "nested"},
        {"backup": left.data},
        {"market": "INDIA"},
        {"profile": left.profile},
        {"cluster": "10"},
        {"cluster": "010"},
    ):
        with pytest.raises(ValueError):
            store.validate_pair(left, replace(right, **change))


def snapshot():
    key = str(uuid4())
    return {
        "profile": str(uuid4()),
        "market": "INDIA",
        "position": 1,
        "tables": {
            "observation": [
                {
                    "delivery": key,
                    "source": "fixture",
                    "venue": "BSE",
                    "observed_ms": 30,
                    "interval_start": 10,
                    "interval_end": 20,
                    "payload": {"issued": True},
                    "rights_epoch": 2,
                    "position": 1,
                }
            ],
            "coverage_page": [{"delivery": key, "page": 1, "expected": 2}],
            "outbox": [
                {"delivery": key, "generation": 3, "rights_epoch": 2, "invalidated": True, "processed_ms": None}
            ],
        },
    }


@pytest.mark.parametrize(
    ("table", "change"),
    [
        ("observation", {"venue": "FX"}),
        ("observation", {"position": True}),
        ("observation", {"observed_ms": 19}),
        ("observation", {"payload": {"bad": float("nan")}}),
        ("observation", {"payload": {"bad": {1: 2}}}),
        ("coverage_page", {"page": True}),
        ("coverage_page", {"expected": 0}),
        ("coverage_page", {"delivery": str(uuid4())}),
        ("outbox", {"generation": True}),
        ("outbox", {"rights_epoch": 2.0}),
        ("outbox", {"invalidated": 1}),
        ("outbox", {"processed_ms": 29}),
    ],
)
def test_reject_invalid_receipt(table, change):
    data = snapshot()
    data["tables"][table][0].update(change)
    with pytest.raises(ValueError):
        store.validate_snapshot(data, "INDIA")


def test_recovery_cannot_enable_and_binds_every_boundary():
    from uuid import UUID

    data = snapshot()
    profile = UUID(data["profile"])
    digest = store.receipt_digest(data)
    restored = store.Checkpoint("INDIA", profile, 4, 1, 2, 9, digest)
    proof = dict(purge_verified=True, tail_reconciled=True, fenced=True)

    def compare(witness, **extra):
        return store.recovery_state(restored, witness, snapshot=data, **{**proof, **extra})

    assert compare(replace(restored)) == "review_required"
    for field in proof:
        assert compare(replace(restored), **{field: 1}) == "quarantined"
    for other in [
        restored,
        None,
        replace(restored, market="FX"),
        replace(restored, rights=3),
        replace(restored, stop_revision=10),
        replace(restored, generation=5),
        replace(restored, position=2),
        replace(restored, profile=uuid4()),
    ]:
        assert compare(other) == "quarantined"
    changed = replace(restored, rights=3)
    assert store.recovery_state(changed, replace(changed), snapshot=data, **proof) == "quarantined"
    data["tables"]["observation"][0]["payload"]["issued"] = 1
    assert compare(replace(restored)) == "quarantined"
    assert digest != store.receipt_digest(data)


@pytest.mark.parametrize("bad", [1e20, -0.0, float("nan")])
def test_unsafe_numbers_do_not_become_receipts(bad):
    data = snapshot()
    from uuid import UUID

    boundary = store.Checkpoint("INDIA", UUID(data["profile"]), 3, 1, 2, 9, store.receipt_digest(data))
    data["tables"]["observation"][0]["payload"]["issued"] = bad
    with pytest.raises(ValueError):
        store.validate_snapshot(data, "INDIA")
    assert (
        store.recovery_state(
            boundary, replace(boundary), snapshot=data, purge_verified=True, tail_reconciled=True, fenced=True
        )
        == "quarantined"
    )


def test_recovery_requires_durable_fence_and_quiescent_outbox():
    from uuid import UUID

    data = snapshot()
    proof = dict(purge_verified=True, tail_reconciled=True, fenced=True)
    for invalidated, generation in ((False, 4), (True, 3), (True, 4)):
        data["tables"]["outbox"][0]["invalidated"] = invalidated
        checkpoint = store.Checkpoint("INDIA", UUID(data["profile"]), generation, 1, 2, 9, store.receipt_digest(data))
        outcome = store.recovery_state(checkpoint, replace(checkpoint), snapshot=data, **proof)
        assert outcome == ("review_required" if invalidated and generation == 4 else "quarantined")


def test_zero_rights_cannot_collect():
    with pytest.raises(ValueError):
        store.Receipt(uuid4(), "fixture", "NSE", 20, {}, 5, 18, 0, 1, 1)


def test_ci_peer_rehearsal_rejects_unverified_scope(tmp_path, monkeypatch):
    from scripts.research_profile_check import validate_ci_scope

    scope = tmp_path / "pg-test"
    scope.mkdir()
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("TF_DISPOSABLE_PG16", raising=False)
    with pytest.raises(RuntimeError):
        validate_ci_scope(scope)
    monkeypatch.setenv("TF_DISPOSABLE_PG16", "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "github-hosted")
    monkeypatch.setenv("RUNNER_OS", "Linux")
    with pytest.raises(RuntimeError):
        validate_ci_scope(tmp_path)


def test_offline_tail_reconciliation_never_revives_removed_content():
    from uuid import UUID

    data = snapshot()
    first = data["tables"]["observation"][0]
    tail = data["tables"]
    empty = dict(data, position=0, tables={k: [] for k in tail})
    mark = store.Checkpoint("INDIA", UUID(data["profile"]), 4, 1, 2, 9, store.receipt_digest(data))
    order = store.RecoveryOrder(mark, frozenset(), 1)
    assert store.reconcile_copy(empty, tail, order) == data
    for revoked in (
        replace(order, removed=frozenset({UUID(first["delivery"])})),
        replace(order, checkpoint=replace(mark, rights=3)),
    ):
        recovered = store.reconcile_copy(empty, tail, revoked)
        assert recovered["tables"]["observation"][0]["payload"] == {"removed": True}
        assert first["payload"] == {"issued": True}
    for bad in (
        replace(mark, rights=1),
        replace(mark, generation=3),
        replace(mark, position=2),
        replace(mark, profile=uuid4()),
        replace(mark, receipt_digest="0" * 64),
    ):
        with pytest.raises(ValueError):
            store.reconcile_copy(empty, tail, replace(order, checkpoint=bad))
    for table in tail:
        with pytest.raises(ValueError):
            store.reconcile_copy(empty, {**tail, table: []}, order)
    with pytest.raises(ValueError):
        replace(order, retention_revision=0)
    with pytest.raises(ValueError):
        replace(order, removed=None)
    with pytest.raises(ValueError):
        replace(order, checkpoint=replace(mark, stop_revision=0))


def test_recovery_authority_precedes_database_access(tmp_path):
    from unittest.mock import Mock

    conn = Mock()
    profile = store.Profile("FX", uuid4(), "10", tmp_path / "source", tmp_path / "backup")
    with pytest.raises(PermissionError):
        store.restore_fenced(conn, profile, {}, {}, lambda *_: None)
    assert not conn.mock_calls


def test_deleted_delivery_cannot_use_alternate_uuid_spelling():
    data = snapshot()
    for rows in data["tables"].values():
        rows[0]["delivery"] = rows[0]["delivery"].replace("-", "")
    with pytest.raises(ValueError):
        store.validate_snapshot(data, "INDIA")


def test_only_witnessed_bytes_reach_recovery(monkeypatch):
    from uuid import UUID

    data = snapshot()
    mark = store.Checkpoint("INDIA", UUID(data["profile"]), 4, 1, 2, 9, store.receipt_digest(data))
    order = store.RecoveryOrder(mark, frozenset(), 1)
    original = store.canonical

    def mutate_after_encoding(value):
        encoded = original(value)
        if isinstance(value, dict) and "tables" in value:
            data["tables"]["observation"][0]["payload"] = {"unexpected": True}
        return encoded

    monkeypatch.setattr(store, "canonical", mutate_after_encoding)
    result = store.reconcile_copy(data, {k: [] for k in store.TABLES}, order)
    assert result["tables"]["observation"][0]["payload"] == {"issued": True}
    assert data["tables"]["observation"][0]["payload"] == {"unexpected": True}


def test_fence_checked_on_exact_witnessed_outbox(monkeypatch):
    from uuid import UUID

    data = snapshot()
    row = data["tables"]["outbox"][0]
    row["invalidated"] = False
    mark = store.Checkpoint("INDIA", UUID(data["profile"]), 4, 1, 2, 9, store.receipt_digest(data))
    order = store.RecoveryOrder(mark, frozenset(), 1)
    original = store.canonical
    row["invalidated"] = True

    def changed_before_encoding(value):
        if isinstance(value, dict) and "tables" in value:
            row["invalidated"] = False
        return original(value)

    monkeypatch.setattr(store, "canonical", changed_before_encoding)
    with pytest.raises(ValueError, match="Unfenced"):
        store.reconcile_copy(data, {k: [] for k in store.TABLES}, order)


@pytest.mark.parametrize("table", store.TABLES)
def test_unknown_recovery_fields_cannot_carry_removed_material(table):
    data = snapshot()
    data["tables"][table][0]["extra"] = "unreviewed"
    with pytest.raises(ValueError, match="Unexpected recovery columns"):
        store.validate_snapshot(data, "INDIA")


def _copies():
    from uuid import UUID

    data = snapshot()
    rows = data["tables"]
    first = str(UUID(int=1))
    for table in rows.values():
        table[0]["delivery"] = first
    notice = dict(origin="issuer", id="one", version="v1", title="Withdrawn")
    rows["observation"][0]["payload"] = dict(format="news.v1", notices=[notice])
    tail = {table: [] for table in rows}
    for position, notices in enumerate(
        (
            [notice],
            [dict(notice, version="v2", title="Amendment"), dict(notice, id="mixed")],
            [dict(notice, id="other", title="Keep")],
        ),
        start=2,
    ):
        for table, items in rows.items():
            tail[table].append(dict(items[0], delivery=str(UUID(int=position))))
        tail["observation"][-1].update(
            position=position, source="relay", payload=dict(format="news.v1", notices=notices)
        )
    return data, tail


def _order(data, tail, removed):
    from uuid import UUID

    combined = {name: data["tables"][name] + rows for name, rows in tail.items()}
    image = dict(data, tables=combined, position=4)
    mark = store.Checkpoint("INDIA", UUID(data["profile"]), 4, 4, 2, 9, store.receipt_digest(image))
    return store.RecoveryOrder(mark, frozenset(UUID(int=n) for n in removed), 1)


@pytest.mark.parametrize("withdrawal", ["base", "relay", "older-rights"])
def test_withdrawal_covers_redelivery_across_base_and_tail(withdrawal):
    data, tail = _copies()
    if withdrawal == "older-rights":
        for name in ("observation", "outbox"):
            data["tables"][name][0]["rights_epoch"] = 1
    removed = {"base": [1], "relay": [2], "older-rights": []}[withdrawal]
    order = _order(data, tail, removed)
    restored = store.reconcile_copy(data, tail, order)
    pages = [r["payload"] for r in restored["tables"]["observation"]]
    assert pages[:3] == [{"removed": True}] * 3
    assert pages[3] == tail["observation"][2]["payload"]
    assert "Withdrawn" not in store.canonical(restored)
    assert data["tables"]["observation"][0]["payload"]["notices"][0]["title"] == "Withdrawn"


def test_unwitnessed_removal_and_unknown_lineage_fail_closed():
    data, tail = _copies()
    with pytest.raises(ValueError, match="Deletion register"):
        store.reconcile_copy(data, tail, _order(data, tail, [5]))
    data["tables"]["observation"][0]["payload"]["notices"][0].pop("origin")
    with pytest.raises(ValueError, match="withdrawal lineage"):
        store.reconcile_copy(data, tail, _order(data, tail, [1]))


def test_postcommit_seal_requires_a_fresh_connection_and_proven_observation(tmp_path):
    from contextlib import nullcontext
    from unittest.mock import Mock

    from psycopg.pq import TransactionStatus

    profile = store.Profile("INDIA", uuid4(), "42", tmp_path.resolve() / "data", tmp_path.resolve() / "backup")
    conn = Mock()
    conn.transaction.return_value = nullcontext()
    conn.info.transaction_status = TransactionStatus.INTRANS
    with pytest.raises(PermissionError, match="postcommit"):
        store.seal_committed(conn, profile, 1, 2)
    conn.execute.assert_not_called()
    conn.info.transaction_status = TransactionStatus.IDLE

    def sealing(stamp, prior=None, count=2):
        rows = iter([("42", 160000, str(profile.data)), (1,), prior, (count, 20), (stamp,)])

        def execute(sql, *_):
            if "INSERT INTO" in sql:
                pytest.fail("Invalid proof must never reach storage")
            return Mock(fetchone=Mock(return_value=next(rows)))

        conn.execute.side_effect = execute
        with pytest.raises(PermissionError, match="Unproven committed"):
            store.seal_committed(conn, profile, 1, 2)

    sealing(19)
    sealing(22, prior=(1, 1, 1, 23))
    sealing(25, count=1)
