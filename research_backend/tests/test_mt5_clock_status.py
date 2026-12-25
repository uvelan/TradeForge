"""Clock preflight uses synthetic W32Time status and never opens a terminal."""
import json
import subprocess
import sys

import pytest

from scripts import diagnose_mt5_time as diag


STATUS = """Leap Indicator: 0(no warning)
Stratum: 3 (secondary reference)
Source: private-host
Last Sync Error: 0 (The command completed successfully.)
Time since Last Good Sync Time: 32.10s
"""


def mock_status(monkeypatch, status=STATUS, code=0):
    def query(args, **kwargs):
        assert diag.Path(args[0]).parts[-2:] == ("System32", "w32tm.exe")
        assert args[1:] == ["/query", "/status", "/verbose"]
        assert kwargs["timeout"] == 5
        return subprocess.CompletedProcess(args, code, status)

    monkeypatch.setattr(diag.platform, "system", lambda: "Windows")
    monkeypatch.setattr(diag.subprocess, "run", query)
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    monkeypatch.setattr(sys, "argv", ["diagnose_mt5_time", "--clock-only"])


def test_clock_only_needs_no_terminal(monkeypatch, capsys):
    mock_status(monkeypatch)
    diag.main()
    raw = capsys.readouterr().out
    assert "private-host" not in raw
    assert json.loads(raw)["synchronized"] is True


@pytest.mark.parametrize("status,code", [
    (STATUS.replace("0(no warning)", "3(not synchronized)"), 0),
    (STATUS.replace("Stratum: 3", "Stratum: 0"), 0),
    (STATUS.replace("Stratum: 3", "Stratum: 16"), 0),
    (STATUS.replace("Error: 0", "Error: 1"), 0),
    (STATUS.replace("32.10s", "3000.10s"), 0),
    (STATUS.replace("32.10s", "unknown"), 0),
    (STATUS.replace("Error: 0", "Error: 0 invalid"), 0),
    (STATUS, 1),
    ("Unrecognized status", 0),
])
def test_clock_only_fails_closed(monkeypatch, capsys, status, code):
    mock_status(monkeypatch, status, code)
    with pytest.raises(SystemExit) as exc:
        diag.main()
    assert exc.value.code == 1
    assert not json.loads(capsys.readouterr().out)["synchronized"]


def test_timeout(monkeypatch):
    mock_status(monkeypatch)

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("w32tm", 5)

    monkeypatch.setattr(diag.subprocess, "run", timeout)
    assert diag.sync_status() == {"available": False, "synchronized": False}
