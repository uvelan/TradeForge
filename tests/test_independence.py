"""Offline regression gates. No API lifespan, provider, database daemon or listener."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.verify_independence import REFERENCE, differences, snapshot, verify_registers


def test_existing_contracts():
    subprocess.run(
        [sys.executable, "-B", "-m", "scripts.verify_independence"],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=120,
    )


def test_same_count_replacement_and_changed_body_are_not_parity():
    body = {"operationId": "report"}
    old = snapshot([("root", "", {"paths": {"/report": {"get": body}}})])
    for path, method, operation in [
        ("/replacement", "get", body),
        ("/report", "post", body),
        ("/report", "get", {**body, "security": [{"role": []}]}),
    ]:
        new = snapshot([("root", "", {"paths": {path: {method: operation}}})])
        assert len(new["operations"]) == len(old["operations"])
        assert differences({**old, "jobs": []}, {**new, "jobs": []})


def test_unknown_permission_expansion_is_not_a_schema_pass(monkeypatch):
    from tradeforge import observation, supervisor_lock

    monkeypatch.setattr(supervisor_lock, "managed", lambda: True)
    expected = {
        "/api/health", "/api/datasets", "/research/api/health", "/research/api/datasets",
        "/research/api/journal", "/research/api/operations/jobs",
    }
    observed = set()

    async def check():
        for key in verify_registers()["operations"]:
            surface, method, path = key.split()
            calls = []

            async def downstream(scope, receive, send, calls=calls):
                calls.append("allowed")

            async def collect(message, calls=calls):
                if message["type"] == "http.response.start":
                    calls.append(message["status"])

            scope = {"type": "http", "method": method, "path": path}
            await observation.ObservationOnly(downstream)(scope, None, collect)
            allowed = method == "GET" and path in expected
            assert calls == (["allowed"] if allowed else [403]), key
            if allowed:
                observed.add(path)
            if surface == "/research":
                calls.clear()
                await observation.ObservationOnly(downstream, research=True)(
                    {**scope, "root_path": surface}, None, collect
                )
                assert calls == (["allowed"] if allowed else [403]), key

        for research in (True, False):
            messages = []

            async def reject_downstream(scope, receive, send):
                pytest.fail("Unexpected WebSocket access")

            async def record(message, messages=messages):
                messages.append(message)

            await observation.ObservationOnly(reject_downstream, research=research)(
                {"type": "websocket"}, None, record
            )
            assert messages == [{"type": "websocket.close", "code": 1008}]

    asyncio.run(check())
    assert observed == expected



@pytest.mark.parametrize("change", ["risk", "pins", "rights", "missing", "jobs", "control"])
def test_reference_changes_need_review(tmp_path, change):
    folder = tmp_path / "reference"
    shutil.copytree(REFERENCE, folder)
    ref = folder / "baseline.json"
    payload = json.loads(ref.read_text(encoding="utf-8"))
    if change == "risk":
        payload["incremental_risk"] = 1
    elif change == "pins":
        del payload["pinned_campaign"]
    elif change == "rights":
        payload["new_order_authority"] = 0  # Wrong type even though 0 == False.
    elif change == "missing":
        del payload["artifacts"]["risk.csv"]
        (folder / "risk.csv").unlink()
    elif change == "jobs":
        jobs = json.loads((folder / "jobs.json").read_text())
        jobs["linux"][0] = "unrelated"
        (folder / "jobs.json").write_text(json.dumps(jobs))
    else:
        (folder / "diagnostic.txt").write_text("substituted control")
    if change not in ("jobs", "control"):
        ref.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unreviewed"):
        verify_registers(folder)



def test_release_manifest():
    jobs = json.loads((REFERENCE / "jobs.json").read_text())
    assert len(set(jobs["linux"])) == 17
    assert len(set(jobs["windows"])) == 12
    assert jobs["windows_trials"] == 3
    assert jobs["private"] == {"backend": 2, "paired": 2, "midnight": 7}


def test_offline_diagnostic_never_touches_inherited_storage(tmp_path):
    data = tmp_path / "sentinel"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "scripts.research_control"],
        cwd=REFERENCE.parents[1],
        env={**os.environ, "TRADEFORGE_DATA_DIR": str(data), "TRADEFORGE_STORAGE": str(data)},
        check=True,
        capture_output=True,
        timeout=90,
        text=True,
    )
    assert result.stdout == (REFERENCE / "diagnostic.txt").read_text()
    assert not data.exists()
