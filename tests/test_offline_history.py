"""Validation-only unit tests. No historical files outside the checked-in references."""

from collections import Counter
from unittest.mock import Mock

import pytest

from scripts import research_offline_history as offline
from scripts import verify_saved_midnight as saved


@pytest.mark.parametrize("variant", ["strict", "baseline"])
@pytest.mark.parametrize("mode", ["approved", "control"])
def test_replay_pins_original_version_and_rejects_wrong_workflow(variant, mode):
    template = {"input_pin": {"version": 3}, "effective_configuration": {"wrong": True}}
    payload = saved.definition_for_reference(template, variant, mode)
    assert payload["input_pin"]["version"] == 2
    assert "effective_configuration" not in payload
    assert payload["calendar_mode"] == ("absent" if mode == "control" else "archived")
    assert saved.requested_version({"definition": payload}, variant, mode)["definition"] == payload
    for change in ({"input_pin": template["input_pin"]}, {"variant": "different"}, {"calendar_mode": "wrong"}):
        with pytest.raises(ValueError):
            saved.requested_version({"definition": {**payload, **change}}, variant, mode)


def test_pending_expiry_annotation_never_waives_a_mismatch():
    def case(reason, ms):
        return {"id": "example", "first_blocker": reason, "events": [{"state": "unfilled", "reason": reason, "ms": ms}]}

    reference = case("SESSION_END", 50)
    observed = case("NO_RETEST", 50)
    with pytest.raises(AssertionError):
        saved.case_receipt(observed, reference, None)
    differences = Counter()
    assert saved.case_receipt(observed, reference, differences) != saved.digest(reference)
    assert differences == {"pending_expiry_reason": 1}
    saved.case_receipt(case("NO_RETEST", 51), reference, differences)
    assert differences == {"pending_expiry_reason": 1, "other": 1}


def test_archive_api_is_narrow_and_offline():
    client = Mock()
    transport = offline.InProcess(None, client)
    with pytest.raises(ValueError):
        transport.get("/api/market/candles", params={"source": "MT5"})
    with pytest.raises(ValueError):
        transport.post(offline.API + "/id/midnight-runs", json={"day": "2027-01-01"})
    with pytest.raises(ValueError):
        transport.get(offline.API + "/id/midnight-live")
    assert not client.mock_calls


def test_private_cli_does_not_echo_exception_text(monkeypatch, capsys):
    monkeypatch.setattr(offline, "evaluate", Mock(side_effect=ValueError("sensitive path or body")))
    monkeypatch.setattr(offline.sys, "argv", ["offline"])
    with pytest.raises(SystemExit) as error:
        offline.main()
    assert str(error.value) == "Private verification failed (ValueError)"
    assert capsys.readouterr() == ("", "")


def test_diagnostic_cli_fails_on_drift(monkeypatch, capsys):
    monkeypatch.setattr(offline.sys, "argv", ["offline"])
    monkeypatch.setattr(offline, "evaluate", lambda: {"midnight": {"test": {"mismatched_cases": 1}}})
    with pytest.raises(SystemExit) as error:
        offline.main()
    assert error.value.code == 1
    assert '"archive_exact": false' in capsys.readouterr().out


def test_complete_comparison_required():
    results = {
        v + "-" + m: dict(
            sessions=522,
            cases=1895 if v == "strict" else 1893,
            duplicate_cases=0,
            missing_cases=0,
            extra_cases=0,
            mismatched_cases=0,
        )
        for v in ("strict", "baseline")
        for m in ("control", "approved")
    }
    assert offline.exact(results)
    assert not offline.exact({})
    results["strict-control"]["mismatched_cases"] = 1
    assert not offline.exact(results)
    results.pop("strict-control")
    assert not offline.exact(results)


def test_all_snapshot_checks_attempted(monkeypatch):
    jobs = dict.fromkeys(offline.sources.SOURCES)
    inspect = Mock(side_effect=ValueError("private"))
    inventory = Mock(return_value=None)
    monkeypatch.setattr(offline.sources, "inspect_source", inspect)
    monkeypatch.setattr(offline.sources, "snapshot_inventory", inventory)
    with pytest.raises(offline.IntegrityError) as error:
        offline.recheck_sources(jobs, jobs)
    assert inspect.call_count == inventory.call_count == len(jobs)
    assert "private" not in str(error.value)


def test_original_simulator_requires_reviewed_source(monkeypatch):
    runner = Mock(return_value=Mock(stdout=b"raise AssertionError('unverified code')"))
    monkeypatch.setattr(offline.subprocess, "run", runner)
    with pytest.raises(offline.IntegrityError, match="identity"):
        offline.archive_simulator()
    assert runner.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"] == "1"
    monkeypatch.setattr(offline, "ARCHIVE_COMMIT", "0" * 40)
    with pytest.raises(offline.IntegrityError, match="different simulator"):
        offline.archive_simulator()
    assert runner.call_count == 1


@pytest.mark.parametrize("archive", [True, False])
def test_source_labels_do_not_override_archive_drift(monkeypatch, capsys, archive):
    runner = Mock(return_value={"midnight": {}})
    monkeypatch.setattr(offline.sys, "argv", ["offline"] + (["--archive-engine"] if archive else []))
    monkeypatch.setattr(offline, "evaluate", runner)
    with pytest.raises(SystemExit) as error:
        offline.main()
    assert error.value.code == 1
    payload = offline.json.loads(capsys.readouterr().out)
    assert payload["archive_exact"] is False
    assert payload["simulator"] == (offline.ARCHIVE_COMMIT if archive else "current")
    assert runner.call_args.kwargs == ({"archive": True} if archive else {})
