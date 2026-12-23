"""Compare the raw decision path and the pre-existing scheduled fill worker separately."""

from copy import deepcopy
import json
import os
import subprocess

import pytest

from scripts.research_lean import DLL, FIELDS, cases, first_difference, fixture, run
from scripts.research_nautilus import validate

DOTNET = os.getenv("TF_LEAN_DOTNET")
needs_lean = pytest.mark.skipif(not DOTNET, reason="Set TF_LEAN_DOTNET after building tools/LeanCheck")


def test_compare_decisions_before_execution_and_keep_exact_integer_fields():
    rows = [dict.fromkeys(FIELDS, 10), dict.fromkeys(FIELDS, 20)]
    assert first_difference(rows, deepcopy(rows)) is None
    for field in FIELDS:
        actual = deepcopy(rows)
        actual[0][field] = 60010 if field == "cutoff_ms" else 11
        assert first_difference(rows, actual)["field"] == field
    actual = deepcopy(rows)
    actual[0]["price"] = 13
    actual[1]["side"] = "BUY"
    assert first_difference(rows, actual)["field"] == "side"
    assert first_difference(rows, rows[:1])["field"] == "row_count"
    assert first_difference(rows, [dict(rows[0], fee=10.0), rows[1]])["field"] == "fee"


def test_schedule_conflicts_are_rejected():
    raw = fixture()
    with pytest.raises(ValueError):
        validate(dict(raw, start=raw["start"] + 60000))
    with pytest.raises(ValueError):
        validate(dict(raw, closed=True))


@needs_lean
def test_real_lean_uses_the_exchange_clock_action_and_fee_boundaries():
    results = {name: run([DOTNET, DLL, "--raw"], job)["rows"] for name, job in cases()}
    regular = results["breakouts"]
    assert [row["side"] for row in regular] == ["BUY", "SELL"]
    assert [row["balance"] for row in regular] == [10000013, 10000024]
    assert regular[0]["entry_ms"] == fixture()["start"] + 31 * 60000
    assert regular[0]["exit_ms"] == fixture()["start"] + 46 * 60000
    assert results["holiday"] == [] and results["short"] == regular[:1]
    assert results["action"][0]["signal"] == "CORPORATE_ACTION"
    assert results["fee_change"][1]["balance"] == 10000020
    assert results["gap"][0]["signal"] == "MINUTE_GAPS"
    assert results["gap"][1]["cutoff_ms"] == regular[1]["cutoff_ms"]
    assert results["thin"][0]["signal"] == "PARTICIPATION_LIMIT"
    assert results["missing_entry"][0]["state"] == results["zero_volume"][0]["state"] == "NO_ENTRY"
    assert results["missing_exit"][0]["balance"] is None
    assert results["missing_exit"][1]["signal"] == "MINUTE_GAPS"
    assert results["missing_exit"][2]["state"] == "BLOCKED"
    with pytest.raises(subprocess.CalledProcessError):
        run([DOTNET, DLL, "--raw"], dict(fixture(), open_ist="09:16"))


@needs_lean
def test_legacy_scheduled_mode_still_consumes_native_orders():
    raw = fixture()
    at = raw["start"] + 31 * 60000
    request = dict(symbol=raw["symbol"], bars=raw["bars"], orders={str(at): 1})
    result = subprocess.run([DOTNET, DLL], input=json.dumps([request]), capture_output=True,
                            text=True, timeout=30, check=True)
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [["TFSYN", at, 1, 10013]]
