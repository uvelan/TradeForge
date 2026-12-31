"""Dependency profiles are materialized offline, before packaging is installed."""

import json
from types import SimpleNamespace

import pytest
from packaging.requirements import Requirement

from scripts import dependency_profiles as profiles
from scripts import market_preview
from scripts import verify_changes as runner

HASH = "--hash=sha256:" + "a" * 64
MT5 = f"MetaTrader5==5.0.6231 ; sys_platform == 'win32' \\\n    {HASH} \\\n    {HASH}\n"
BASE = f"packaging==26.3 {HASH}\n"
DEV = f"pytest==9.2.0 {HASH}\n"


def locks(root, runtime=BASE + MT5, dev=DEV):
    (root / profiles.RUNTIME).write_text(runtime, encoding="utf-8")
    (root / profiles.VERIFICATION).write_text(dev, encoding="utf-8")


@pytest.mark.parametrize("os_name,public,verification,mt5", [
    ("posix", False, True, False),
    ("nt", True, True, False),
    ("nt", True, False, False),
    ("nt", False, True, True),
    ("nt", False, False, True),
])
def test_complete_logical_lines(tmp_path, monkeypatch, os_name, public, verification, mt5):
    locks(tmp_path)
    monkeypatch.setattr(profiles, "os", SimpleNamespace(name=os_name))
    result = profiles.render(tmp_path, verification=verification, public=public)
    assert result.count(HASH) == 1 + int(verification) + 2 * int(mt5)
    assert ("pytest==" in result) == verification
    assert ("MetaTrader5==" in result) == mt5
    assert all(not line.startswith("--") for line in result.splitlines())


@pytest.mark.parametrize("bad", [
    "", "foo==1", HASH, "foo==1 " + HASH[:-1], BASE + BASE, BASE + "bar==1 \\",
    "-r other.lock", "--index-url https://example.com", "pytest==9.2.0 " + HASH,
])
def test_incomplete_or_overlapping_profiles_fail(tmp_path, bad):
    locks(tmp_path, runtime=bad)
    with pytest.raises(ValueError):
        profiles.render(tmp_path, verification=True, public=True)


def test_direct_dependencies_and_role_boundaries():
    baseline = profiles.profile(profiles.ROOT, verification=False, public=True)
    combined = profiles.profile(profiles.ROOT, verification=True, public=True)
    assert {"lxml", "pandas", "starlette", "packaging"} <= baseline.keys()
    assert not {"pytest", "pytest-cov", "ruff", "metatrader5"} & baseline.keys()
    assert {"pytest", "pytest-cov", "ruff", "mypy", "pip-audit"} <= combined.keys()
    assert "metatrader5" not in combined
    for name, pins in [("requirements.in", baseline), ("requirements-dev.in", combined)]:
        for line in (profiles.ROOT / name).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                req = Requirement(line)
                if req.name.lower() == "metatrader5":
                    assert req.marker
                    continue
                assert pins[req.name.lower()][0] in req.specifier


def test_runtime_does_not_require_verifier_tools(tmp_path, monkeypatch):
    locks(tmp_path)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    versions = {"packaging": "26.3"}

    def version(name):
        if name not in versions:
            raise runner.PackageNotFoundError(name)
        return versions[name]

    monkeypatch.setattr(runner, "version", version)
    runner.dependencies(["restart"], without_mt5=True)
    with pytest.raises(ValueError, match="verification.*pytest=="):
        runner.dependencies(["backend"], without_mt5=True)
    versions["pytest"] = "9.2.0"
    runner.dependencies(["backend"], without_mt5=True)
    versions["packaging"] = "0.0"
    with pytest.raises(ValueError, match="runtime.*packaging=="):
        runner.dependencies(["restart"], without_mt5=True)


def test_preview_includes_both_lock_digests(tmp_path, monkeypatch):
    locks(tmp_path)
    for name in runner.LOCKS:
        file = tmp_path / name
        if not file.exists():
            file.parent.mkdir(exist_ok=True)
            file.write_text(json.dumps({"name": name}))
    monkeypatch.setattr(market_preview, "ROOT", tmp_path)
    before = market_preview.build_identity("same")
    locks(tmp_path, dev=DEV.replace("9.2.0", "9.2.1"))
    assert market_preview.build_identity("same") != before
