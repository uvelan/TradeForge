"""Only source inspection. No worker imports, control changes or process launches."""

import ast

import pytest

from scripts import research_owner_check as check


def test_active_source_register_is_complete():
    result = check.check()
    assert not result["host_verified"] and not result["transfer_authorized"]
    assert len(result["manual"]) == 20
    assert result["manual"]["history"] == "Route by source"
    assert len(result["schedules"]) == 8
    assert {key for key, value in result["schedules"].items() if value == "Interactive only"} == {
        "RECORD/FX",
        "RECOVERY/FX",
        "PAPER_START/FX",
    }
    assert "arrival_capture" in str(result["launch_sites"])
    assert "acquisition.py" in str(result["owners"])
    assert result["owners"]["scripts/india_paper.py"].startswith("Excluded")
    assert "External" in result["owners"]["scripts/install-midnight-daily.ps1"]
    assert "model-training" in str(result["launch_sites"])
    assert any("job_ownership.supervise" in call for call in result["launch_sites"][check.APP + "venue_status.py"])


def test_registration_comparison_preserves_handles_targets_and_duplicates():
    source = check._read(check.ROOT, check.APP + "main.py")
    original = check.manual(ast.parse(source))
    line = "connected = start(connected_forward.supervise(stop))"
    assert (
        check.manual(ast.parse(source.replace("connected_forward.supervise(stop)", "forward_routes.supervise(stop)")))
        != original
    )
    for changed in (
        source.replace(line, ""),
        source.replace(line, line + "\n        " + line),
        source.replace("routine = start(", "connected = start("),
        source.replace("start = workers.start", "start = other.start"),
        source.replace(line, line + "\n        start(hidden(stop))"),
    ):
        with pytest.raises(ValueError):
            check.manual(ast.parse(changed))


def test_schedule_checks_keys_before_dict_collapse_and_no_interactive_transfer():
    source = check._read(check.ROOT, check.APP + "job_ownership.py")
    expected = check.schedules(ast.parse(source))
    assert check.schedules(ast.parse(source.replace('("ROUTINE", "NSE")', '("ROUTINE", "LOCAL")'))) != expected
    for change in (
        source.replace('("ROUTINE", "BSE")', '("ROUTINE", "NSE")'),
        source.replace('{"RECORD", "RECOVERY", "PAPER_START"}', '{"RECORD", "RECOVERY", "ROUTINE"}'),
        source.replace("JOBS = {", 'JOBS = {("BACKUP", "LOCAL"): ("new", "job"),'),
    ):
        with pytest.raises(ValueError):
            check.schedules(ast.parse(change))


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        ("research_backend/app/job_ownership.py", "enabled=False", "enabled=True"),
        ("research_backend/app/job_ownership.py", "spec.refresh_external or spec.coach", "False"),
        ("research_backend/app/main.py", "await asyncio.gather(task, return_exceptions=True)", "pass"),
        ("scripts/install-midnight-daily.ps1", "--capture", "--other"),
    ],
)
def test_preserved_disable_and_shutdown_guards(tmp_path, path, old, new):
    import json

    register = json.loads(check._read(check.ROOT, "docs/runtime-owners.json"))
    expected = register["sources"][path]["sha256"]
    source = check._read(check.ROOT, path, expected)
    assert old in source
    path_copy = tmp_path / "probe"
    path_copy.write_bytes(source.replace(old, new).encode())
    with pytest.raises(ValueError, match="disablement drift"):
        check._read(tmp_path.resolve(), "probe", expected)


def test_unregistered_writer_is_detected_without_import(tmp_path):
    import shutil

    for path in check.PINS:
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(check.ROOT / path, dest)
    import json

    paths = json.loads((tmp_path / "docs/runtime-owners.json").read_bytes())["sources"]
    for name in paths:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(check.ROOT / name, path)
    (tmp_path / check.APP / "added.py").write_text(
        "from asyncio import create_task as launch\nraise RuntimeError()\nlaunch(work())\n"
    )
    with pytest.raises(ValueError, match="Unclassified launch"):
        check.check(tmp_path)
