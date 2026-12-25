"""Explicit quarantined fixture identities shared across TradeForge packages."""
from __future__ import annotations

import json
from pathlib import Path

_INVENTORY_PATH = Path(__file__).resolve().parents[1] / "research_backend" / "app" / "quarantined_capture.json"
_INVENTORY = json.loads(_INVENTORY_PATH.read_text(encoding="utf-8"))
SYNTHETIC_SESSIONS = frozenset(item["id"] for item in _INVENTORY["sessions"])
SYNTHETIC_PARTITIONS = frozenset(item["dataset_id"] for item in _INVENTORY["partitions"])
SYNTHETIC_MANIFESTS = frozenset(item["id"] for item in _INVENTORY["manifests"])


def require_market_partition(dataset_id: str) -> None:
    if dataset_id in SYNTHETIC_PARTITIONS:
        raise ValueError("QUARANTINED_SYNTHETIC_CAPTURE")
