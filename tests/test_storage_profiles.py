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
    restored = store.Checkpoint("INDIA", profile, 3, 1, 2, 9, digest)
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
        replace(restored, generation=4),
        replace(restored, position=2),
        replace(restored, profile=uuid4()),
    ]:
        assert compare(other) == "quarantined"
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
