"""W2-D regression tests: upload bounds, XML hardening, and credential hygiene."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import os
import xml.etree.ElementTree as ET

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from starlette.responses import JSONResponse

from research_backend.app import agent_model, domain
from research_backend.app.main import (
    BI5_UPLOAD_MAX_BYTES,
    BodySizeLimitMiddleware,
    DEFAULT_BODY_MAX_BYTES,
    MULTIPART_OVERHEAD_BYTES,
    REVIEWED_ARCHIVE_MAX_BYTES,
    _BodyTooLarge,
    app as research_app,
)
from research_backend.app.markets import filing_import, intelligence


async def _drive_middleware(
    middleware: BodySizeLimitMiddleware,
    *,
    path: str = "/api/test",
    method: str = "POST",
    headers: list[tuple[bytes, bytes]] | None = None,
    chunks: list[bytes],
):
    sent: list[dict] = []
    pulled = 0
    chunk_iter = iter(chunks)
    app_called = False

    async def receive():
        nonlocal pulled
        try:
            chunk = next(chunk_iter)
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}
        pulled += 1
        return {"type": "http.request", "body": chunk, "more_body": pulled < len(chunks)}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers or [],
    }

    await middleware(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body, pulled


def _echo_app_factory(called: list[bool], *, swallow_error: bool = False):
    async def app(scope, receive, send):
        called.append(True)
        total = 0
        try:
            while True:
                msg = await receive()
                if msg["type"] == "http.request":
                    total += len(msg.get("body", b""))
                    if not msg.get("more_body", False):
                        break
                elif msg["type"] == "http.disconnect":
                    break
        except _BodyTooLarge:
            if not swallow_error:
                raise
            resp = JSONResponse({"detail": "swallowed"}, status_code=500)
            await resp(scope, receive, send)
            return
        resp = JSONResponse({"received": total}, status_code=200)
        await resp(scope, receive, send)

    return app


def test_body_size_middleware_declared_content_length_exact_and_over():
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called), default_max_bytes=10)

    status, body, pulled = asyncio.run(
        _drive_middleware(mw, headers=[(b"content-length", b"10")], chunks=[b"0123456789"])
    )
    assert status == 200 and pulled == 1 and called == [True]
    assert b'"received":10' in body

    called.clear()
    status, _, pulled = asyncio.run(
        _drive_middleware(mw, headers=[(b"content-length", b"11")], chunks=[b"01234567890"])
    )
    assert status == 413 and pulled == 0 and called == []


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"not-a-number")],
        [(b"content-length", b"-5")],
        [(b"content-length", b"10"), (b"content-length", b"12")],
    ],
)
def test_body_size_middleware_rejects_invalid_content_length(headers):
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called), default_max_bytes=100)
    status, _, pulled = asyncio.run(_drive_middleware(mw, headers=headers, chunks=[b"abc"]))
    assert status == 400 and pulled == 0 and called == []


def test_body_size_middleware_rejects_huge_digit_content_length_without_500():
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called), default_max_bytes=100)
    status, _, pulled = asyncio.run(
        _drive_middleware(mw, headers=[(b"content-length", b"9" * 5000)], chunks=[])
    )
    assert status == 413 and pulled == 0 and called == []


def test_middleware_order_host_and_origin_fire_before_413_and_cors_applies(client):
    oversized = b'{"x":"' + (b"a" * DEFAULT_BODY_MAX_BYTES) + b'"}'
    bad_host = client.post(
        "/api/risk/evaluate",
        content=oversized,
        headers={"Host": "evil.example", "Content-Type": "application/json"},
    )
    assert bad_host.status_code == 400
    bad_origin = client.post(
        "/api/risk/evaluate",
        content=oversized,
        headers={"Origin": "https://evil.example", "Content-Type": "application/json"},
    )
    assert bad_origin.status_code == 403
    allowed_origin = "http://127.0.0.1:5173"
    too_large = client.post(
        "/api/risk/evaluate",
        content=oversized,
        headers={"Origin": allowed_origin, "Content-Type": "application/json"},
    )
    assert too_large.status_code == 413
    assert too_large.headers.get("access-control-allow-origin") == allowed_origin


def test_parse_safe_xml_rejects_lone_surrogate_as_xml_security_error():
    from research_backend.app.markets.filing_import import XMLSecurityError, parse_safe_xml

    with pytest.raises(XMLSecurityError):
        parse_safe_xml("<root>\ud800</root>")


def test_body_size_middleware_chunked_exact_and_streaming_abort():
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called), default_max_bytes=10)

    status, body, pulled = asyncio.run(
        _drive_middleware(mw, headers=[], chunks=[b"1234", b"5678", b"90"])
    )
    assert status == 200 and pulled == 3 and b'"received":10' in body

    # No Content-Length header; must abort on the overflowing chunk without pulling chunk #4.
    status, _, pulled = asyncio.run(
        _drive_middleware(mw, headers=[], chunks=[b"1234", b"5678", b"901", b"never-read"])
    )
    assert status == 413 and pulled == 3


def test_body_size_middleware_underdeclared_content_length_and_swallowed_error():
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called, swallow_error=True), default_max_bytes=8)

    status, _, pulled = asyncio.run(
        _drive_middleware(
            mw,
            headers=[(b"content-length", b"4")],
            chunks=[b"1234", b"56789", b"never-read"],
        )
    )
    assert status == 413 and pulled == 2


def test_route_body_size_limits_and_reviewed_upload_boundary(client):
    oversized_json = b'{"x":"' + (b"a" * DEFAULT_BODY_MAX_BYTES) + b'"}'
    resp = client.post(
        "/api/risk/evaluate",
        content=oversized_json,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413

    exact_reviewed = client.post(
        "/api/market/import/reviewed",
        files={"file": ("exact.csv", b"a" * REVIEWED_ARCHIVE_MAX_BYTES, "text/csv")},
    )
    assert exact_reviewed.status_code == 422

    over_reviewed = client.post(
        "/api/market/import/reviewed",
        files={"file": ("over.csv", b"a" * (REVIEWED_ARCHIVE_MAX_BYTES + 1), "text/csv")},
    )
    assert over_reviewed.status_code == 413


def test_body_size_middleware_strips_root_path_and_covers_forex_bi5():
    called: list[bool] = []
    mw = BodySizeLimitMiddleware(_echo_app_factory(called))

    async def call_with_root(root_path: str, path: str, length: int):
        sent: list[dict] = []
        scope = {
            "type": "http",
            "method": "POST",
            "root_path": root_path,
            "path": path,
            "headers": [(b"content-length", str(length).encode("ascii"))],
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await mw(scope, receive, send)
        return next(m["status"] for m in sent if m["type"] == "http.response.start")

    # Non-matching prefix must fall back to default 4 MiB limit.
    assert asyncio.run(call_with_root("/research", "/researcher/api/market/import/bi5", DEFAULT_BODY_MAX_BYTES + 1)) == 413
    # Mounted /research/api/market/import/reviewed enforces 1 MiB + 64 KiB cap.
    reviewed_cap = REVIEWED_ARCHIVE_MAX_BYTES + MULTIPART_OVERHEAD_BYTES
    assert asyncio.run(call_with_root("/research", "/research/api/market/import/reviewed", reviewed_cap + 1)) == 413

    # End-to-end mounted app test for /research/api/market/import/bi5 and /research/api/market/import/reviewed.
    mounted = FastAPI()
    mounted.mount("/research", research_app)
    mounted_client = TestClient(mounted, base_url="http://localhost")

    over_default_bi5 = mounted_client.post(
        "/research/api/market/import/bi5",
        params={"symbol": "EURUSD", "day": "2099-01-01", "hour": 0},
        files={"file": ("future.bi5", b"\x00" * (DEFAULT_BODY_MAX_BYTES + 1024), "application/octet-stream")},
    )
    assert over_default_bi5.status_code == 422

    over_reviewed_body = mounted_client.post(
        "/research/api/market/import/reviewed",
        content=b"x" * (reviewed_cap + 1),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert over_reviewed_body.status_code == 413

    # /api/forex/bi5 allows >4 MiB up to 40_000_000 + multipart overhead.
    over_default_forex = mounted_client.post(
        "/research/api/forex/bi5",
        params={"symbol": "EURUSD", "hour": 0},
        files={"file": ("wrong.bi5", b"\x00" * (DEFAULT_BODY_MAX_BYTES + 1024), "application/octet-stream")},
    )
    assert over_default_forex.status_code == 422

    bi5_cap = BI5_UPLOAD_MAX_BYTES + MULTIPART_OVERHEAD_BYTES
    assert asyncio.run(call_with_root("/research", "/research/api/forex/bi5", bi5_cap + 1)) == 413
    assert asyncio.run(call_with_root("/research", "/research/api/market/import/bi5", bi5_cap + 1)) == 413


def test_read_package_bytes_rejects_oversized_directory_and_symlink(tmp_path, monkeypatch):
    monkeypatch.setattr(domain, "EXPORT_DIR", tmp_path)
    pkg_id = "PKG-W2D-1"
    data = b"0123456789"
    target = tmp_path / f"{pkg_id}.zip"
    target.write_bytes(data)
    record = {"id": pkg_id, "location": str(target), "sha256": sha256(data).hexdigest()}

    assert domain.read_package_bytes(record, max_bytes=10) == data
    with pytest.raises(HTTPException) as too_big:
        domain.read_package_bytes(record, max_bytes=9)
    assert too_big.value.status_code == 413

    dir_id = "PKG-W2D-DIR"
    dir_path = tmp_path / f"{dir_id}.zip"
    dir_path.mkdir()
    with pytest.raises(HTTPException) as non_file:
        domain.read_package_bytes({"id": dir_id, "location": str(dir_path), "sha256": ""}, missing_status=404)
    assert non_file.value.status_code == 404

    hardlink_id = "PKG-W2D-HLINK"
    hardlink_path = tmp_path / f"{hardlink_id}.zip"
    try:
        os.link(target, hardlink_path)
    except OSError:
        pass
    else:
        with pytest.raises(HTTPException) as hl_exc:
            domain.read_package_bytes(
                {"id": hardlink_id, "location": str(hardlink_path), "sha256": sha256(data).hexdigest()},
                missing_status=404,
            )
        assert hl_exc.value.status_code == 404
        hardlink_path.unlink()

    outside = tmp_path.parent / f"{tmp_path.name}-outside.zip"
    outside.write_bytes(data)
    link_id = "PKG-W2D-LINK"
    link_path = tmp_path / f"{link_id}.zip"
    try:
        link_path.symlink_to(outside)
    except OSError as exc:
        if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
            raise
        # Unprivileged Windows desktops can still exercise a real NTFS redirect.
        # The provisioned Linux job always requires the file symlink itself.
        import _winapi
        elsewhere = tmp_path.parent / f"{tmp_path.name}-junction"
        elsewhere.mkdir()
        _winapi.CreateJunction(str(elsewhere), str(link_path))
        assert link_path.is_junction() and link_path.resolve() == elsewhere.resolve()
        print("Windows file symlink privilege unavailable. Exercising NTFS junction.")
    else:
        assert link_path.is_symlink() and link_path.resolve() == outside.resolve()
    with pytest.raises(HTTPException) as sym_exc:
        domain.read_package_bytes(
            {"id": link_id, "location": str(link_path), "sha256": sha256(data).hexdigest()},
            missing_status=404,
        )
    assert sym_exc.value.status_code == 404


def test_parse_safe_xml_allows_valid_encodings_and_exact_bounds():
    utf8 = b'<?xml version="1.0" encoding="utf-8"?><root><item>ok</item></root>'
    assert filing_import.parse_safe_xml(utf8, max_bytes=len(utf8)).tag == "root"

    utf16le_bom = b"\xff\xfe" + '<?xml version="1.0" encoding="utf-16"?><root><n>1</n></root>'.encode("utf-16-le")
    assert filing_import.parse_safe_xml(utf16le_bom).findtext("n") == "1"

    utf16be_bom = b"\xfe\xff" + '<?xml version="1.0" encoding="utf-16-be"?><root><n>2</n></root>'.encode("utf-16-be")
    assert filing_import.parse_safe_xml(utf16be_bom).findtext("n") == "2"

    utf16le_nobom = "<root><n>3</n></root>".encode("utf-16-le")
    assert filing_import.parse_safe_xml(utf16le_nobom).findtext("n") == "3"

    utf16be_nobom = "<root><n>4</n></root>".encode("utf-16-be")
    assert filing_import.parse_safe_xml(utf16be_nobom).findtext("n") == "4"

    declared_utf16_str = '<?xml version="1.0" encoding="UTF-16"?><root><n>5</n></root>'
    assert filing_import.parse_safe_xml(declared_utf16_str).findtext("n") == "5"

    latin1 = '<?xml version="1.0" encoding="iso-8859-1"?><root>£</root>'.encode("iso-8859-1")
    assert filing_import.parse_safe_xml(latin1).text == "£"

    # Exact element & depth boundaries succeed; +1 fails.
    exact_elems = "<r><a/><b/></r>"
    assert filing_import.parse_safe_xml(exact_elems, max_elements=3).tag == "r"
    with pytest.raises(filing_import.XMLSecurityError):
        filing_import.parse_safe_xml(exact_elems, max_elements=2)

    exact_depth = "<a><b><c/></b></a>"
    assert filing_import.parse_safe_xml(exact_depth, max_depth=3).tag == "a"
    with pytest.raises(filing_import.XMLSecurityError):
        filing_import.parse_safe_xml(exact_depth, max_depth=2)

    with pytest.raises(filing_import.XMLSecurityError):
        filing_import.parse_safe_xml(utf8, max_bytes=len(utf8) - 1)


@pytest.mark.parametrize(
    "payload",
    [
        b'<!doctype foo [<!entity x "boom">]><foo>&x;</foo>',
        b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><lolz>&lol2;</lolz>',
        b"\xff\xfe" + '<!doctype x []><x/>'.encode("utf-16-le"),
        b"\xfe\xff" + '<!ENTITY x "y"><x/>'.encode("utf-16-be"),
        '<!doctype x []><x/>'.encode("utf-16-le"),
        '<!entity x "y"><x/>'.encode("utf-16-be"),
        b'<?xml version="1.0" encoding="iso-8859-1"?><!DOCTYPE r []><r/>',
        b'<?xml version="1.0" encoding="utf-7"?><r/>',
        b'<?xml version="1.0" encoding="bogus"?><r/>',
        b"\xff\xfe\x00\x00" + "<r/>".encode("utf-32-le"),
        b'\xef\xbb\xbf<?xml version="1.0" encoding="iso-8859-1"?><r/>',
        b'<?xml version="1.0"' + (b" " * 600) + b' encoding="utf-7"?><r/>',
        '<?xml version="1.0"' + (" " * 600) + ' encoding="utf-7"?><r/>',
        b"<r>\x00</r>",
    ],
)
def test_parse_safe_xml_rejects_dtd_entities_and_bad_encodings(payload):
    with pytest.raises(filing_import.XMLSecurityError):
        filing_import.parse_safe_xml(payload)


def test_parse_safe_xml_rejects_malformed_and_attribute_flood():
    with pytest.raises(ET.ParseError):
        filing_import.parse_safe_xml("<root><unclosed></root>")

    attrs = " ".join(f'a{i}="v"' for i in range(205))
    with pytest.raises(filing_import.XMLSecurityError):
        filing_import.parse_safe_xml(f"<root {attrs}/>")


def test_filing_import_and_notices_reject_unsafe_xml(monkeypatch):
    req = filing_import.FilingFile(
        venue="NSE",
        symbol="TCS",
        isin="INE467B01029",
        sector="IT",
        source="https://www.bseindia.com/filing.xml",
        published="2025-01-10T10:00:00+05:30",
        period="2024-12-31",
        frequency="QUARTERLY",
        scope="CONSOLIDATED",
        unit="inr",
        format="xbrl",
        content='<?xml version="1.0" encoding="utf-16"?><!doctype x []><x/>',
    )
    with pytest.raises(HTTPException) as exc:
        filing_import.parse(req, 1_736_500_000_000)
    assert exc.value.status_code == 422

    async def fake_read(*_args, **_kwargs):
        return b"\xff\xfe" + '<!doctype rss [<!entity x "boom">]><rss/>'.encode("utf-16-le")

    monkeypatch.setattr(intelligence.p, "read", fake_read)
    with pytest.raises(HTTPException) as rss_exc:
        asyncio.run(intelligence.notices())
    assert rss_exc.value.status_code == 422


def test_agent_model_requires_explicit_tradeforge_key(monkeypatch):
    monkeypatch.delenv("TRADEFORGE_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "dummy-ambient-sentinel-not-a-key")
    assert agent_model._key() == ""
    with pytest.raises(HTTPException) as exc:
        agent_model.decision_engine(None, "openai")
    assert exc.value.status_code == 503

    real_client = httpx.Client
    with monkeypatch.context() as ctx:
        ctx.setattr(
            httpx,
            "Client",
            lambda **kw: real_client(
                transport=httpx.MockTransport(lambda req: httpx.Response(500)),
                timeout=1,
            ),
        )
        assert agent_model.status()["openai"]["state"] == "Not configured"

    monkeypatch.setenv("TRADEFORGE_OPENAI_API_KEY", "  dummy-explicit-sentinel  ")
    assert agent_model._key() == "dummy-explicit-sentinel"


def test_agent_model_save_uses_fsync_and_cleans_temp_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_model.config, "MARKET_DIR", tmp_path)
    rows = [{"id": "s1", "adaptive": {"n": 1}, "model": {"decisions": []}}]
    cash = {"quantity": 1, "override": None}

    fsync_calls: list[int] = []
    real_fsync = os.fsync

    def record_fsync(fd):
        fsync_calls.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", record_fsync)
    first = agent_model.save(rows, cash, {}, "NSE", "ollama")
    assert len(fsync_calls) == 1
    folder = tmp_path / "model-replay"
    assert list(folder.glob("*.tmp")) == []
    saved_path, = list(folder.glob("*.json"))
    original_bytes = saved_path.read_bytes()
    assert agent_model.saved(rows, cash, {}, "NSE") == first

    def fail_fsync(_fd):
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="simulated fsync failure"):
        agent_model.save(rows, cash, {}, "NSE", "ollama")
    assert list(folder.glob("*.tmp")) == []
    assert saved_path.read_bytes() == original_bytes

    monkeypatch.setattr(os, "fsync", real_fsync)

    def fail_replace(_src, _dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        agent_model.save(rows, cash, {}, "NSE", "ollama")
    assert list(folder.glob("*.tmp")) == []
    assert saved_path.read_bytes() == original_bytes
