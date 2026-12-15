import json
from unittest.mock import MagicMock

import pytest

from scripts import terminal


@pytest.mark.parametrize("command", ["start", "background", "install", "upgrade"])
def test_refuse_competing_service(command, monkeypatch, tmp_path):
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(tmp_path))
    monkeypatch.delenv("TRADEFORGE_DATA_DIR", raising=False)
    monkeypatch.setattr(terminal.sys, "argv", ["terminal", command])
    factory = MagicMock()
    probe = factory.return_value.__enter__.return_value
    probe.connect_ex.return_value = 0
    monkeypatch.setattr(terminal.socket, "socket", factory)
    with pytest.raises(ValueError, match="separate API"):
        terminal.main()
    probe.connect_ex.assert_called_once_with(("127.0.0.1", 8000))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("token", [None, "../" + "x" * 29, "0" * 33])
def test_invalid_receipt_never_writes_stop(tmp_path, token):
    control = tmp_path / ".terminal-control"
    control.mkdir()
    receipt = control / "running.json"
    receipt.write_text(json.dumps({"nonce": token}))
    with pytest.raises(ValueError, match="control record"):
        terminal.stop(tmp_path)
    assert list(tmp_path.rglob("*")) == [control, receipt]


def test_disallow_split_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("TRADEFORGE_STORAGE", str(tmp_path))
    monkeypatch.setenv("TRADEFORGE_DATA_DIR", str(tmp_path / "elsewhere"))
    with pytest.raises(ValueError, match="standard research"):
        terminal.profile()


def test_launcher_declares_capability_before_ui_boot(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    page = '<html><head><script type="module" src="main.js"></script></head></html>'
    (tmp_path / "index.html").write_text(page)
    (tmp_path / "catalog.html").write_text("catalog")
    app = FastAPI()
    terminal.mount_terminal(app, tmp_path)
    with TestClient(app) as client:
        for path in ("/", "/index.html"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.text.index('name="tradeforge-mt5" content="disabled"') < response.text.index("<script")
        assert client.get("/catalog.html").text == "catalog"
    assert (tmp_path / "index.html").read_text() == page


def test_launcher_refuses_an_unmarked_build(tmp_path):
    from fastapi import FastAPI

    (tmp_path / "index.html").write_text("invalid")
    with pytest.raises(ValueError, match="mark terminal offline"):
        terminal.mount_terminal(FastAPI(), tmp_path)
