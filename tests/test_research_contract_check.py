"""A schema build for one market never reuses the other market's process."""

import json
import subprocess
import sys
from pathlib import Path


def test_profile_schema_contracts():
    root = Path(__file__).resolve().parents[1]
    receipts = []
    for market in ("INDIA", "FX"):
        raw = subprocess.check_output(
            [sys.executable, "-B", "-m", "scripts.research_contract_check", market], cwd=root, timeout=100
        )
        result = json.loads(raw)
        assert result.pop("market") == market
        receipts.append(result)
    assert (
        receipts[0]
        == receipts[1]
        == json.loads((root / "docs/independence-v2-contract.json").read_text(encoding="utf8"))
    )
