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


def test_difference_proof_binds_exact_fields_and_identity():
    original = {
        "id": "case",
        "session": "sample",
        "first_blocker": "SESSION_END",
        "events": [{"state": "unfilled", "reason": "SESSION_END", "ms": 100}],
    }
    changed = dict(original, first_blocker="NO_RETEST", events=[dict(original["events"][0], reason="NO_RETEST")])
    proofs = []
    saved.case_receipt(changed, original, Counter(), proofs=proofs)
    assert proofs == [
        {
            "sample_sha256": saved.digest(["sample", "case"]),
            "archive_sha256": saved.digest(original),
            "observed_sha256": saved.digest(changed),
            "difference": "pending_expiry_reason",
        }
    ]
    saved.case_receipt(dict(changed, events=[dict(changed["events"][0], ms=101)]), original, Counter(), proofs=proofs)
    assert proofs[-1]["difference"] == "other"
    assert proofs[0]["observed_sha256"] != proofs[-1]["observed_sha256"]


def test_dual_requires_two_complete_bound_captures(monkeypatch, tmp_path, capsys):
    from copy import deepcopy

    from scripts import midnight_diagnostic as dual

    history = dual.expected_history()
    # Independent public pin includes every session and case projection, and the 34 individual proofs.
    assert saved.digest(history) == "106090bd44eadaa63bdbde5038fea9a0bfd9750c624022b66c82e98dd3fecc4f"
    assert not offline.exact(history)
    assert all(len(row["proofs"]) == (17 if name.startswith("baseline") else 0) for name, row in history.items())
    monkeypatch.setattr(dual, "expected_history", lambda: history)
    actual = dual.identity("candidate")
    monkeypatch.setattr(dual, "identity", lambda leg: actual)
    chart = dict(
        candle_count=24,
        closed_prefixes_checked=25,
        append_invariance_checks=24,
        fixed_cutoff_future_input_checks=24,
        one_second_before_close_checks=24,
    )
    candidate = dict(
        charts=dict(EURUSD=chart, GBPUSD=chart),
        historical_only=True,
        browser_restart_verified=False,
        simulator="current",
        archive_exact=False,
        midnight=deepcopy(history),
        diagnostic=dict(actual, sources_sha256="1" * 64),
    )
    main = deepcopy(candidate)
    main["diagnostic"].update(implementation_sha256=dual.MAIN_IMPLEMENTATION, leg="main")
    receipt = dual.compare(main, candidate)
    assert receipt["dual_reference"] and not receipt["archive_exact"]
    with pytest.raises(ValueError):
        dual.compare(candidate, candidate)
    with pytest.raises(ValueError):
        dual.compare(main, main)
    for field in ("engine_sha256", "implementation_sha256", "main_commit", "harness_sha256", "sources_sha256"):
        with pytest.raises(ValueError):
            dual.compare(dict(main, diagnostic=dict(main["diagnostic"], **{field: "0" * 64})), candidate)
    for mutation in (
        {"simulator": offline.ARCHIVE_COMMIT},
        {"archive_exact": True},
        {"charts": {}},
        {"browser_restart_verified": True},
        {"historical_only": 1},
    ):
        with pytest.raises(ValueError):
            dual.compare(main, dict(candidate, **mutation))
    for change in (
        lambda r: r.pop("strict-control"),
        lambda r: r["strict-approved"].update(sessions=521),
        lambda r: r["baseline-control"].update(projection_sha256="1" * 64),
        lambda r: r["baseline-approved"].update(duplicate_cases=1),
        lambda r: r["baseline-control"]["proofs"].pop(),
        lambda r: r["baseline-control"]["proofs"].append(r["baseline-control"]["proofs"][0]),
        lambda r: r["baseline-approved"]["proofs"][1].update(r["baseline-approved"]["proofs"][0]),
        lambda r: r["baseline-control"]["proofs"][0].update(observed_sha256="2" * 64),
        lambda r: r["baseline-control"]["proofs"][0].update(difference="other"),
    ):
        altered = deepcopy(history)
        change(altered)
        with pytest.raises(ValueError):
            dual.compare(main, dict(candidate, midnight=altered))
        # Agreement between two equally wrong runs cannot override the archive.
        with pytest.raises(ValueError):
            dual.compare(dict(main, midnight=altered), dict(candidate, midnight=altered))
    a, b = tmp_path / "main.json", tmp_path / "candidate.json"
    a.write_text(saved.canonical(main))
    b.write_text(saved.canonical(candidate))
    monkeypatch.setattr(offline.sys, "argv", ["dual", "--main", str(a), "--candidate", str(b)])
    dual.main()
    assert offline.json.loads(capsys.readouterr().out) == receipt
    b.write_text('{"sensitive":1,"sensitive":2}')
    with pytest.raises(SystemExit) as err:
        dual.main()
    assert str(err.value) == "Dual reference failed (ValueError)"
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("leg", ["main", "candidate"])
def test_capture_does_not_change_archive_verdict(monkeypatch, capsys, leg):
    runner = Mock(return_value={"midnight": {}})
    monkeypatch.setattr(offline, "evaluate", runner)
    monkeypatch.setattr(offline.sys, "argv", ["offline", "--diagnostic", leg])
    with pytest.raises(SystemExit) as err:
        offline.main()
    assert err.value.code == 1 and offline.json.loads(capsys.readouterr().out)["archive_exact"] is False
    runner.assert_called_once_with(diagnostic=leg)
    monkeypatch.setattr(offline.sys, "argv", ["offline", "--diagnostic", leg, "--archive-engine"])
    with pytest.raises(SystemExit) as err:
        offline.main()
    assert err.value.code == 2 and runner.call_count == 1


def test_main_identity_rejects_an_unpinned_overlay(monkeypatch):
    from scripts import midnight_diagnostic as dual

    monkeypatch.setattr(dual, "_manifest", lambda names: "f" * 64)
    with pytest.raises(ValueError, match="clean main"):
        dual.identity("main")
    monkeypatch.setattr(dual.midnight_backtest, "simulate", object())
    with pytest.raises(ValueError, match="simulator"):
        dual.identity("candidate")
