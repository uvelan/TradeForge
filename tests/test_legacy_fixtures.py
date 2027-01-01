"""Keep imports and temp profile overrides out of the rest of the suite."""

import subprocess
import sys
from pathlib import Path


def test_legacy_payloads_and_origin_denials():
    subprocess.run(
        [sys.executable, "-B", "-m", "scripts.legacy_fixtures"],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=120,
    )
