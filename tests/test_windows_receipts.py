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
            groups[group]["full_fixture_digest"] = "b" * 64
            groups[group]["full_hours"] = {"EURUSD": None, "GBPUSD": None}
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
        dict(head="candidate", status="PASS", completed=["preview"], fixture_digest="b" * 64,
             cohort="full", reopened=True, core_digest="a" * 64, hours={"EURUSD": None, "GBPUSD": None},
             coverage=dict(sessions=95, missingHours=[{"symbol":s} for s in ("EURUSD","GBPUSD")]))))
    with pytest.raises(FileNotFoundError):
        trial.publish(tmp_path, "smoke")
    (tmp_path / "paired-public.json").write_text(json.dumps(
        dict(head="candidate", status="PASS", completed=["preview"], fixture_digest="a" * 64,
             cohort="fixed-95", reopened=True, core_digest="a" * 64, hours={},
             coverage=dict(sessions=95, missingHours=[]))))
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


def test_full_probes_must_account_for_only_the_two_optional_hours():
    groups = records()
    smoke = groups["smoke"]
    smoke["full_hours"]["EURUSD"] = "c" * 64
    smoke["full_hours"]["GBPUSD"] = "e" * 64
    smoke["full_fixture_digest"] = "c" * 64
    assert trial.compare(groups.values(), IDENTITY)["backend"] == 7
    groups["control"]["full_hours"]["EURUSD"] = "d" * 64
    with pytest.raises(ValueError, match="Conflicting public hour"):
        trial.compare(groups.values(), IDENTITY)
    groups["control"]["full_hours"].update(smoke["full_hours"])
    with pytest.raises(ValueError, match="Public preview drift"):
        trial.compare(groups.values(), IDENTITY)
    smoke["full_hours"].pop("GBPUSD")
    with pytest.raises(ValueError, match="Missing public hour"):
        trial.compare(groups.values(), IDENTITY)


@pytest.mark.parametrize("change", [
    {"status": "FAIL"}, {"reopened": False}, {"cohort": "full"}, {"head": "other"},
    {"core_digest": "b" * 64}, {"fixture_digest": "c" * 64},
    {"hours": {"EURUSD": None}}, {"coverage": {"sessions": 96, "missingHours": []}},
])
def test_invalid_fixed_cohort_cannot_substitute_for_full_public(tmp_path, change):
    full = dict(head="candidate", status="PASS", completed=["preview"], fixture_digest="c" * 64,
                cohort="full", reopened=True, core_digest="a" * 64, hours={"EURUSD": "b"*64, "GBPUSD": None},
                coverage=dict(sessions=96, missingHours=[{"symbol":"GBPUSD"}]))
    paired = dict(full, cohort="fixed-95", hours={}, coverage=dict(sessions=95, missingHours=[]),
                  fixture_digest="a"*64)
    (tmp_path / "public.json").write_text(json.dumps(full))
    (tmp_path / "paired-public.json").write_text(json.dumps({**paired, **change}))
    with pytest.raises(ValueError):
        trial.public_pair(tmp_path, "candidate")


def test_fixed_profile_is_an_independent_local_copy(tmp_path, monkeypatch):
    from contextlib import closing

    from scripts import market_preview, public_catalog

    full = tmp_path / "tradeforge-preview"
    paired = tmp_path / "tradeforge-paired-preview"
    full.mkdir()
    paired.mkdir()
    with closing(public_catalog.connect(full, writing=True)) as conn:
        conn.execute("INSERT INTO failures VALUES ('nse-rss','unavailable')")
        conn.commit()
    monkeypatch.setattr(market_preview, "PROFILE", paired)
    assert market_preview.trial_catalog()["unavailable"] == ["nse-rss"]
    with closing(public_catalog.connect(paired, writing=True)) as conn:
        conn.execute("DELETE FROM failures")
        conn.commit()
    with closing(public_catalog.connect(full)) as conn:
        assert public_catalog.stats(conn)["unavailable"] == ["nse-rss"]


def test_fixed_archive_does_not_contact_optional_endpoint(monkeypatch):
    from unittest.mock import MagicMock

    from scripts import public_market_history as public

    client = MagicMock()
    monkeypatch.setattr(public.httpx, "Client", client)
    monkeypatch.setattr(public, "equity", lambda *args: {"provider": "equity"})
    monkeypatch.setattr(public, "forex", lambda *args: [])
    monkeypatch.setattr(public, "extra_archives", lambda *args: None)
    fetch = MagicMock(side_effect=public.HTTPException(404, "absent"))
    monkeypatch.setattr(public, "public_hour", fetch)
    fixed, missing = public.load_public(include_optional_hours=False)
    assert fixed and not missing and not fetch.called
    full, missing = public.load_public()
    assert full == fixed and fetch.call_count == 2
    assert {row["symbol"] for row in missing} == {"EURUSD", "GBPUSD"}
