"""Compatibility re-export of quarantined fixture identities from tradeforge.provenance."""
from tradeforge.provenance import (
    _INVENTORY,
    SYNTHETIC_MANIFESTS,
    SYNTHETIC_PARTITIONS,
    SYNTHETIC_SESSIONS,
)


def require_market_partition(dataset_id):
    # Read module global so tests monkeypatching archive_provenance.SYNTHETIC_PARTITIONS stay effective.
    if dataset_id in SYNTHETIC_PARTITIONS:
        raise ValueError("QUARANTINED_SYNTHETIC_CAPTURE")


__all__ = [
    "_INVENTORY",
    "SYNTHETIC_MANIFESTS",
    "SYNTHETIC_PARTITIONS",
    "SYNTHETIC_SESSIONS",
    "require_market_partition",
]
