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


def test_reviewed_inputs_are_local_only(monkeypatch):
    import pytest

    from scripts import legacy_compare, legacy_reviewed

    monkeypatch.setenv("CI", "true")
    with pytest.raises(PermissionError):
        legacy_compare.native_reference(reviewed=True)
    with pytest.raises(PermissionError):
        legacy_reviewed.collect()
    with pytest.raises(SystemExit):
        legacy_reviewed.main()


def test_reviewed_pair_rechecks_both_legs(monkeypatch):
    import pytest

    from scripts import legacy_reviewed as gate

    for key in ("CI", "GITHUB_ACTIONS"):
        monkeypatch.delenv(key, raising=False)
    changes = iter(("initial", "different"))
    monkeypatch.setattr(gate.sources, "preflight", lambda jobs: {"paired": {}})
    monkeypatch.setattr(gate.sources, "inspect_source", lambda *_: None)
    monkeypatch.setattr(gate.sources, "snapshot_inventory", lambda *_: next(changes))
    monkeypatch.setattr(gate, "native_reference", lambda **kw: {})
    monkeypatch.setattr(gate, "collect", lambda: {})
    with pytest.raises(SystemExit, match="ValueError"):
        gate.main()


def test_import_guard_binds_exact_physical_control_file(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import pytest

    from scripts.legacy_compare import verify_imports

    root = tmp_path.resolve() / "control"
    root.mkdir()
    expected = root / "probe.py"
    expected.write_text("marker = 1")
    sibling = root / "other.py"
    sibling.write_bytes(expected.read_bytes())
    outside = tmp_path / "probe.py"
    outside.write_bytes(expected.read_bytes())
    alias = root / ".." / root.name / "probe.py"
    for path in (expected, alias):
        monkeypatch.setitem(sys.modules, "probe", SimpleNamespace(__file__=str(path)))
        verify_imports(root, ("probe",))
    for path in (sibling, outside, None):
        monkeypatch.setitem(sys.modules, "probe", SimpleNamespace(__file__=path))
        with pytest.raises(RuntimeError, match="Unexpected control import"):
            verify_imports(root, ("probe",))
