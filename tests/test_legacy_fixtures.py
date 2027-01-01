"""Keep imports and temp profile overrides out of the rest of the suite."""

import subprocess
import sys
from pathlib import Path


def test_legacy_payloads_and_origin_denials():
    subprocess.run(
        [sys.executable, "-B", "-m", "scripts.legacy_fixtures"],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=330,
    )


def test_native_comparison_rejects_content_and_status_drift():
    from copy import deepcopy

    import pytest

    from scripts.legacy_compare import CONTROL, inventory, require_match

    expected = {"control_commit": CONTROL, "fixtures": {"request": {"sha256": "one", "status": 200, "bytes": 12}}}
    for name, value in (("sha256", "two"), ("bytes", 11), ("status", 201)):
        candidate = deepcopy(expected)
        candidate["fixtures"]["request"][name] = value
        with pytest.raises(ValueError):
            require_match(expected, candidate)
        with pytest.raises(ValueError):
            require_match(inventory(expected, {"request"}), inventory(candidate, {"request"}))
        if name == "status":
            with pytest.raises(ValueError):
                require_match(inventory(expected), inventory(candidate))


def test_only_reviewed_files_can_enter_control(tmp_path, monkeypatch):
    import shutil

    import pytest

    from scripts import legacy_compare as compare
    from scripts.verify_independence import REFERENCE

    source = tmp_path.resolve() / "source"
    root = tmp_path.resolve() / "harness"
    (root / "scripts").mkdir(parents=True)
    (root / "docs").mkdir()
    for name in compare.HARNESS:
        shutil.copyfile(compare.ROOT / name, root / name)
    shutil.copytree(REFERENCE, root / "docs/independence")
    monkeypatch.setattr(compare, "ROOT", root)
    unknown = ("scripts/legacy_other.py", "docs/independence/other.txt")
    for name in unknown:
        (root / name).write_text("unlisted", encoding="utf8")
    compare.export_harness(source)
    assert all(not (source / name).exists() for name in unknown)
    before = compare.harness_digest()
    (root / compare.HARNESS[0]).write_text("changed", encoding="utf8")
    assert before != compare.harness_digest()
    (root / "docs/independence/baseline.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError):
        compare.export_harness(source)
