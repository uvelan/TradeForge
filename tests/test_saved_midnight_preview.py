"""Only pre-browser loopback readiness is eligible for retry."""

from unittest.mock import Mock

import httpx
import pytest

from scripts import verify_saved_midnight_browser as preview


def test_preview_waits_for_proxy_and_never_retries_browser_failure(tmp_path, monkeypatch):
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.return_value = 0
    monkeypatch.setattr(preview.subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(preview, "free_port", lambda: 4181)
    get = Mock(side_effect=[httpx.RemoteProtocolError("Server disconnected"), httpx.Response(200)])
    monkeypatch.setattr(httpx.Client, "get", get)
    with pytest.raises(httpx.RemoteProtocolError, match="browser failed"):
        with preview.frontend_preview(8800, tmp_path) as url:
            assert url == "http://127.0.0.1:4181"
            raise httpx.RemoteProtocolError("browser failed")
    assert get.call_count == 2
    assert "Server disconnected" in (tmp_path / "startup.log").read_text()
    proc.terminate.assert_called_once()


def test_preview_stops_at_readiness_deadline(tmp_path, monkeypatch):
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.return_value = 0
    monkeypatch.setattr(preview.subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(preview, "free_port", lambda: 4181)
    monkeypatch.setattr(preview, "time", Mock(monotonic=Mock(side_effect=[0, 1, 31])))
    monkeypatch.setattr(httpx.Client, "get", Mock(side_effect=httpx.ReadTimeout("idle")))
    with pytest.raises(RuntimeError, match="did not reach"):
        with preview.frontend_preview(8800, tmp_path):
            pytest.fail("Unready proxy was accepted")
    proc.terminate.assert_called_once()
