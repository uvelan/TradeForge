"""Run the identical public journeys on the recorded Git revision, without fetching any source."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CONTROL = "b530621d52aa49ebc4e1df267f49b5718ddd12c1"
SCRIPT = """import json, pathlib
from scripts import legacy_fixtures
result = legacy_fixtures.collect()
from research_backend.app import main
from tradeforge import api
if not all(pathlib.Path(mod.__file__).resolve().is_relative_to(pathlib.Path.cwd())
           for mod in (main, api, legacy_fixtures)):
    raise RuntimeError('Unexpected application import')
print(json.dumps(result, sort_keys=True))
"""


REVIEWED = """import json
from scripts import legacy_reviewed
print(json.dumps(legacy_reviewed.collect(),sort_keys=True))
"""

HARNESS = (
    "docs/legacy-cash-inputs.json",
    "docs/legacy-strategy-inputs.json",
    "scripts/legacy_archive.py",
    "scripts/legacy_capture.py",
    "scripts/legacy_cases.py",
    "scripts/legacy_cash.py",
    "scripts/legacy_commands.py",
    "scripts/legacy_compare.py",
    "scripts/legacy_controls.py",
    "scripts/legacy_crt.py",
    "scripts/legacy_desk.py",
    "scripts/legacy_feeds.py",
    "scripts/legacy_fixtures.py",
    "scripts/legacy_history.py",
    "scripts/legacy_lab.py",
    "scripts/legacy_london.py",
    "scripts/legacy_manual.py",
    "scripts/legacy_markets.py",
    "scripts/legacy_midnight.py",
    "scripts/legacy_offline_fx.py",
    "scripts/legacy_quotes.py",
    "scripts/legacy_replay.py",
    "scripts/legacy_reviewed.py",
    "scripts/legacy_strategies.py",
    "scripts/verify_independence.py",
)


def _public_file(path):
    source = ROOT / path
    if source.resolve(strict=True) != source or not source.is_file():
        raise ValueError("Unsafe public fixture file")
    return source


def harness_digest():
    checksum = hashlib.sha256()
    for name in HARNESS:
        data = _public_file(name).read_bytes().replace(b"\r\n", b"\n")
        checksum.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return checksum.hexdigest()


def export_harness(source):
    from scripts.verify_independence import BASELINE_SHA256

    manifest = "docs/independence/baseline.json"
    data = _public_file(manifest).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != BASELINE_SHA256:
        raise ValueError("Unreviewed reference manifest")
    for name in (*HARNESS, manifest, *("docs/independence/" + k for k in json.loads(data)["artifacts"])):
        target = source / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(_public_file(name), target)


def native_reference(*, reviewed=False):
    """Export fresh code, keeping the release application and baseline in different processes."""
    if reviewed and (not __debug__ or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")):
        raise PermissionError("Private fixtures are local only")
    with TemporaryDirectory(prefix="legacy-") as parent:
        source = Path(parent) / "source"
        bundle = Path(parent) / "control.zip"
        env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
        env.pop("PYTHONPATH", None)
        subprocess.run(
            ["git", "--no-replace-objects", "archive", "--format=zip", "-o", str(bundle), CONTROL],
            cwd=ROOT,
            env=env,
            check=True,
            timeout=60,
        )
        with zipfile.ZipFile(bundle) as archive:
            archive.extractall(source)
        export_harness(source)
        control = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", REVIEWED if reviewed else SCRIPT],
            cwd=source,
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if reviewed else None,
            timeout=150,
        )
        return json.loads(control.stdout)


def require_match(expected, actual):
    if expected != actual or expected.get("control_commit") != CONTROL:
        bad = sorted(
            k
            for k in set(actual["fixtures"]) | set(expected["fixtures"])
            if actual["fixtures"].get(k) != expected["fixtures"].get(k)
        )
        raise ValueError(f"Legacy fixture drift {bad}")


def inventory(receipt, portable=()):
    # The content and size of a native file path or compression stream can
    # differ by platform. Never remove either from the same-platform comparison.
    return {
        **receipt,
        "fixtures": {
            name: {k: v for k, v in row.items() if name in portable or k not in ("bytes", "sha256")}
            for name, row in receipt["fixtures"].items()
        },
    }
