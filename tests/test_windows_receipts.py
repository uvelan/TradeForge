"""Independent checks on trial coverage, using synthetic receipts only."""

import copy
import json

import pytest

from scripts import verify_changes as runner
from scripts import windows_receipts as trial

IDENTITY = {"sha": "candidate", "tree": "fixture", "locks": {"test.lock": "v1"}, "run": "1", "attempt": "2"}


def records():
    nodes = [*trial.ALLOWED, "a", "b", "c", "d"]
    browsers = [json.dumps(["chromium", "trade.spec.ts", [title], repeat])
                for title in ("entry", "exit", "ledger") for repeat in range(2)]
    groups = {}
    for group, names in trial.SCHEDULE.items():
        jobs = {}
        for name in names:
            item = {"status": "PASS"}
            if name == "backend":
                actual = nodes[:] if group == "control" else nodes[trial.BACKENDS.index(group)::6]
                item.update(collection=[*nodes, *runner.LINUX_WORKERS], executed=actual,
                            skips=sorted(set(actual).intersection(trial.ALLOWED)))
            elif name in runner.BROWSERS:
                ids = browsers[trial.BROWSERS.index(group)::3] if group in trial.BROWSERS else browsers[:]
                item.update(collection=ids, executed=ids[:], skips=[])
            else:
                item.update(exit_code=0, seconds=2.3)
            jobs[name] = item
        groups[group] = dict(identity=copy.deepcopy(IDENTITY), group=group, status="PASS", jobs=jobs)
        if group in ("control", "smoke"):
            groups[group]["public_head"] = IDENTITY["sha"]
            groups[group]["fixture_digest"] = "a" * 64
    return groups


@pytest.mark.parametrize("missing", trial.ALLOWED)
def test_identical_omission_in_both_collections_fails(missing):
    producers = records()
    for group in ("control", *trial.BACKENDS):
        backend = producers[group]["jobs"]["backend"]
        for field in ("collection", "executed", "skips"):
            if missing in backend[field]:
                backend[field].remove(missing)
    with pytest.raises(ValueError, match="Missing required Windows fixture"):
        trial.compare(producers.values(), IDENTITY)


def test_trial_covers_whole_verifier():
    require = trial.compare(records().values(), IDENTITY)
    assert require == {**dict.fromkeys(runner.BROWSERS, 6), "backend": 7}
    assert len(runner.REPOSITORY_JOBS) == 13


@pytest.mark.parametrize("change", [
    lambda r: r.pop("recording"),
    lambda r: r["control"].pop("public_head"),
    lambda r: r["smoke"].update(public_head="stale"),
    lambda r: r["smoke"].pop("fixture_digest"),
    lambda r: r["control"].pop("fixture_digest"),
    lambda r: r["smoke"].update(fixture_digest="b" * 64),
    lambda r: [r[k].update(fixture_digest="x" * 64) for k in ("smoke", "control")],
    lambda r: r["smoke"]["jobs"].pop("restart"),
    lambda r: r["smoke"]["jobs"]["restart"].pop("exit_code"),
    lambda r: r["smoke"]["jobs"]["unit"].update(exit_code=1),
    lambda r: r["replay"]["jobs"]["midnight-fixtures"].pop("seconds"),
    lambda r: r["replay"]["jobs"].pop("midnight-fixtures"),
    lambda r: r["replay"].update(status="CANCELLED"),
    lambda r: r["control"]["jobs"]["default"].update(status="INCOMPLETE"),
    lambda r: r["backend-0"]["jobs"]["backend"].update(executed=[]),
    lambda r: r["backend-1"]["jobs"]["backend"]["collection"].pop(),
    lambda r: r["backend-0"]["jobs"]["backend"]["skips"].clear(),
    lambda r: r["backend-0"]["jobs"]["backend"]["executed"].append("a"),
    lambda r: r["control"]["jobs"]["backend"]["executed"].pop(),
    lambda r: r["control"]["jobs"]["backend"]["executed"].append(runner.LINUX_WORKERS[0]),
    lambda r: r["browser-1"]["jobs"]["default"]["skips"].append("missing"),
    lambda r: r["browser-2"]["jobs"]["default"]["executed"].pop(),
    lambda r: r["browser-2"]["jobs"]["default"].update(collection=["foreign"], executed=["foreign"]),
    lambda r: r["browser-2"]["jobs"].update(default=r["browser-3"]["jobs"]["default"]),
    lambda r: r.update(copy=copy.deepcopy(r["backend-2"])),
    *[lambda r, key=k: r["browser-1"]["identity"].update({key: "stale"}) for k in IDENTITY],
])
def test_incomplete_or_mismatched_comparison_fails(change):
    data = records()
    change(data)
    with pytest.raises(ValueError):
        trial.compare(data.values(), IDENTITY)


def test_backend_receipt_matches_xml_and_allowlist(tmp_path):
    node, reason = next(iter(trial.ALLOWED.items()))
    (tmp_path / "collection.json").write_text(json.dumps([node]))
    outcomes = tmp_path / "outcomes.json"
    xml = tmp_path / "tests.xml"
    xml.write_text(f'<testsuite><testcase><skipped message="{reason}"/></testcase></testsuite>')
    outcomes.write_text(json.dumps({"executed": [node], "skips": {node: reason}}))
    assert trial.receipt("backend", tmp_path)["skips"] == [node]
    xml.write_text("<testsuite><testcase/></testsuite>")
    with pytest.raises(ValueError, match="skip mismatch"):
        trial.receipt("backend", tmp_path)
    outcomes.write_text(json.dumps({"executed": [node], "skips": {node: reason + " extra"}}))
    with pytest.raises(ValueError, match="Unexpected"):
        trial.receipt("backend", tmp_path)


def test_playwright_failure_or_wrong_count_fails(tmp_path):
    xml = tmp_path / "tests.xml"
    (tmp_path / "browser.json").write_text(json.dumps(
        {"collected": ["t"], "passed": ["t"], "status": "passed"}))
    xml.write_text("<testsuite><testcase/></testsuite>")
    assert trial.receipt("default", tmp_path)["executed"] == ["t"]
    xml.write_text("<testsuite><testcase/><testcase/></testsuite>")
    with pytest.raises(ValueError, match="count"):
        trial.receipt("default", tmp_path)
    xml.write_text("<testsuite><testcase><failure/></testcase></testsuite>")
    with pytest.raises(ValueError, match="failure"):
        trial.receipt("default", tmp_path)


def test_smoke_requires_command_and_preview_receipts(monkeypatch, tmp_path):
    monkeypatch.setattr(trial, "identity", lambda: IDENTITY)
    result = dict(status="PASS", seconds=1, exit_code=0, argv=["npm", "run", "test"])
    monkeypatch.setattr(runner, "execute", lambda job, *_args, **_kw: dict(result, job=job))
    with pytest.raises(FileNotFoundError):
        trial.publish(tmp_path, "smoke")
    (tmp_path / "public.json").write_text(json.dumps(
        dict(head="candidate", status="PASS", completed=["preview"])))
    with pytest.raises(ValueError, match="fixture digest"):
        trial.publish(tmp_path, "smoke")
    (tmp_path / "public.json").write_text(json.dumps(
        dict(head="candidate", status="PASS", completed=["preview"], fixture_digest="a" * 64)))
    trial.publish(tmp_path, "smoke")
    assert trial.load(tmp_path / "trial.json")["fixture_digest"] == "a" * 64
    assert set(trial.load(tmp_path / "trial.json")["jobs"]) == set(trial.SCHEDULE["smoke"])
    with pytest.raises(ValueError):
        trial.receipt("build", tmp_path)
    result["exit_code"] = 1
    with pytest.raises(ValueError, match="unsuccessful command"):
        trial.publish(tmp_path, "smoke")


def test_browser_shard_preserves_original_command_and_repeat(tmp_path):
    _, args = runner.command("default", tmp_path, 1)
    env = {}
    runner.trial_reporter(args, tmp_path, env, 2)
    assert "--shard=2/3" in args
    assert env["TF_BROWSER_RECEIPT"] == str(tmp_path / "browser.json")
    assert "--reporter=list,junit" not in args
    assert any(x.startswith("--reporter=list,junit,") for x in args)
    assert "repeatEachIndex" in (tmp_path / "identity.cjs").read_text()


@pytest.mark.parametrize("state", ["failure", "cancelled", "skipped"])
def test_compare_cannot_use_failed_producers(tmp_path, monkeypatch, state):
    monkeypatch.setenv("TF_MATRIX_RESULT", state)
    monkeypatch.setenv("TF_CONTROL_RESULT", "success")
    monkeypatch.setattr("sys.argv", ["compare", "--compare", str(tmp_path)])
    with pytest.raises(ValueError, match="Control or matrix"):
        trial.main()
