from datetime import UTC, date, datetime
import gzip
from io import BytesIO
import json
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import pytest

from research_backend.app import binance, crt_forward_quotes, midnight_weekly
from scripts import midnight_exness

_REAL_HTTPX_CLIENT = httpx.Client


class _ChunkStream(httpx.SyncByteStream):
    def __init__(self, chunks):
        self._chunks = chunks
        self.closed = False
        self.read_called = False

    def __iter__(self):
        self.read_called = True
        yield from self._chunks

    def close(self):
        self.closed = True


def _mock_client(monkeypatch, module, handler, *, expected_timeout):
    def make_client(**kw):
        assert kw.get("trust_env") is False
        assert kw.get("follow_redirects") is False
        assert kw.get("timeout") == expected_timeout
        return _REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(module.httpx, "Client", make_client)


def test_binance_returns_closed_crypto_candles_only(client, monkeypatch):
    now = int(datetime.now(UTC).timestamp() * 1000)
    current = now // 60_000 * 60_000

    def handler(request):
        assert str(request.url).startswith(binance.KLINES_URL)
        assert dict(request.url.params) == {"symbol": "BTCUSDT", "interval": "1m", "limit": "11"}
        assert request.headers.get("accept-encoding") == "identity"
        rows = [[ts, "20", "23", "18", "21", "4", ts + 59_999] for ts in (current - 60_000, current)]
        return httpx.Response(
            200,
            stream=httpx.ByteStream(json.dumps(rows).encode()),
            headers={"Content-Type": "application/json"},
            request=request,
        )

    _mock_client(monkeypatch, binance, handler, expected_timeout=8)
    query = "/api/market/candles?timeframe=M1&source=BINANCE_SPOT&limit=10&symbol="
    result = client.get(query + "BTCUSDT").json()
    assert result["source"] == "BINANCE_SPOT"
    assert result["synthetic"] is False
    assert result["candles"] == [{"time": current // 1000 - 60, "open": 20, "high": 23, "low": 18, "close": 21}]
    assert client.get(query + "EURUSD").status_code == 422


def test_binance_rejects_redirects_and_oversized_streams(client, monkeypatch):
    query = "/api/market/candles?timeframe=M1&source=BINANCE_SPOT&limit=10&symbol=BTCUSDT"

    # Redirect must not be followed
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(302, headers={"Location": "https://evil.example/klines"}, request=req),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503

    # Gzip bomb rejected immediately without reading/decompressing stream
    bomb_stream = _ChunkStream([gzip.compress(b"A" * (binance.MAX_RESPONSE_BYTES + 100_000))])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            stream=bomb_stream,
            request=req,
        ),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert not bomb_stream.read_called
    assert bomb_stream.closed

    # Duplicate Content-Encoding smuggling gzip rejected
    dup_enc = _ChunkStream([b"[]"])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(
            200,
            headers=[("Content-Encoding", "identity"), ("Content-Encoding", "gzip")],
            stream=dup_enc,
            request=req,
        ),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert not dup_enc.read_called
    assert dup_enc.closed

    # Malformed and duplicate Content-Length headers rejected
    for bad_headers in (
        [("Content-Length", "abc")],
        [("Content-Length", "-5")],
        [("Content-Length", "2"), ("Content-Length", "2")],
    ):
        bad_stream = _ChunkStream([b"[]"])
        _mock_client(
            monkeypatch,
            binance,
            lambda req, h=bad_headers, s=bad_stream: httpx.Response(200, headers=h, stream=s, request=req),
            expected_timeout=8,
        )
        assert client.get(query).status_code == 503
        assert not bad_stream.read_called
        assert bad_stream.closed

    # Declared oversized Content-Length rejected before streaming body
    declared_stream = _ChunkStream([b"[]"])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(
            200,
            headers={"Content-Length": str(binance.MAX_RESPONSE_BYTES + 1)},
            stream=declared_stream,
            request=req,
        ),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert not declared_stream.read_called
    assert declared_stream.closed

    # Misleading small Content-Length with oversized multi-chunk stream rejected and closed
    lying_stream = _ChunkStream([b"x" * 600_000, b"x" * 600_000])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(
            200,
            headers={"Content-Length": "10"},
            stream=lying_stream,
            request=req,
        ),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert lying_stream.closed

    # Absent Content-Length with oversized stream rejected and closed
    absent_stream = _ChunkStream([b"x" * (binance.MAX_RESPONSE_BYTES + 1)])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(200, stream=absent_stream, request=req),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert absent_stream.closed

    # Exact cap boundary with identity encoding accepted; cap + 1 across chunks rejected
    now = int(datetime.now(UTC).timestamp() * 1000)
    current = now // 60_000 * 60_000
    payload = json.dumps([[current - 60_000, "20", "23", "18", "21", "4", current - 1]]).encode()
    monkeypatch.setattr(binance, "MAX_RESPONSE_BYTES", len(payload))
    exact_stream = _ChunkStream([payload[:20], payload[20:]])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(200, headers={"Content-Encoding": "identity"}, stream=exact_stream, request=req),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 200
    assert exact_stream.closed

    over_stream = _ChunkStream([payload[:20], payload[20:], b" "])
    _mock_client(
        monkeypatch,
        binance,
        lambda req: httpx.Response(200, stream=over_stream, request=req),
        expected_timeout=8,
    )
    assert client.get(query).status_code == 503
    assert over_stream.closed


def test_midnight_weekly_fetch_enforces_client_policy_and_byte_cap(monkeypatch):
    def check_headers(req):
        assert req.headers.get("accept-encoding") == "identity"

    gzip_stream = _ChunkStream([gzip.compress(b"A" * (midnight_weekly.MAX_CALENDAR_BYTES + 1000))])
    _mock_client(
        monkeypatch,
        midnight_weekly,
        lambda req: (check_headers(req), httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=gzip_stream, request=req))[1],
        expected_timeout=5,
    )
    with pytest.raises(ValueError, match="Unsupported calendar content encoding"):
        midnight_weekly._fetch()
    assert not gzip_stream.read_called
    assert gzip_stream.closed

    oversized = _ChunkStream([b"x" * (midnight_weekly.MAX_CALENDAR_BYTES + 1)])
    _mock_client(
        monkeypatch,
        midnight_weekly,
        lambda req: httpx.Response(200, headers={"Content-Length": "5"}, stream=oversized, request=req),
        expected_timeout=5,
    )
    with pytest.raises(ValueError, match="Oversized calendar response"):
        midnight_weekly._fetch()
    assert oversized.closed

    # Exact cap succeeds; cap + 1 across chunks fails
    monkeypatch.setattr(midnight_weekly, "MAX_CALENDAR_BYTES", 10)
    exact = _ChunkStream([b"01234", b"56789"])
    _mock_client(
        monkeypatch,
        midnight_weekly,
        lambda req: httpx.Response(200, headers={"Content-Length": "10"}, stream=exact, request=req),
        expected_timeout=5,
    )
    assert midnight_weekly._fetch() == b"0123456789"
    assert exact.closed

    over = _ChunkStream([b"01234", b"56789", b"!"])
    _mock_client(
        monkeypatch,
        midnight_weekly,
        lambda req: httpx.Response(200, stream=over, request=req),
        expected_timeout=5,
    )
    with pytest.raises(ValueError, match="Oversized calendar response"):
        midnight_weekly._fetch()
    assert over.closed

    _mock_client(
        monkeypatch,
        midnight_weekly,
        lambda req: httpx.Response(301, headers={"Location": "https://evil.example/cal.json"}, request=req),
        expected_timeout=5,
    )
    with pytest.raises(httpx.HTTPStatusError):
        midnight_weekly._fetch()


def test_crt_forward_quotes_month_enforces_client_policy_and_byte_cap(monkeypatch):
    month = date(2026, 12, 1)

    gzip_stream = _ChunkStream([gzip.compress(b"A" * 100_000)])
    _mock_client(
        monkeypatch,
        crt_forward_quotes,
        lambda req: (
            req.headers.get("accept-encoding") == "identity" or pytest.fail("Missing Accept-Encoding: identity"),
            httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=gzip_stream, request=req),
        )[1],
        expected_timeout=30,
    )
    with pytest.raises(ValueError, match="Unsupported Exness content encoding"):
        crt_forward_quotes._month("EURUSD", month)
    assert not gzip_stream.read_called
    assert gzip_stream.closed

    declared = _ChunkStream([b"zip"])
    _mock_client(
        monkeypatch,
        crt_forward_quotes,
        lambda req: httpx.Response(
            200,
            headers={"Content-Length": str(crt_forward_quotes.MAX_ARCHIVE_BYTES + 1)},
            stream=declared,
            request=req,
        ),
        expected_timeout=30,
    )
    with pytest.raises(ValueError, match="Invalid monthly archive size"):
        crt_forward_quotes._month("EURUSD", month)
    assert not declared.read_called
    assert declared.closed

    dup_len = _ChunkStream([b"zip"])
    _mock_client(
        monkeypatch,
        crt_forward_quotes,
        lambda req: httpx.Response(
            200,
            headers=[("Content-Length", "3"), ("Content-Length", "3")],
            stream=dup_len,
            request=req,
        ),
        expected_timeout=30,
    )
    with pytest.raises(ValueError, match="Content-Length"):
        crt_forward_quotes._month("EURUSD", month)
    assert not dup_len.read_called
    assert dup_len.closed

    _mock_client(
        monkeypatch,
        crt_forward_quotes,
        lambda req: httpx.Response(302, headers={"Location": "https://evil.example/archive.zip"}, request=req),
        expected_timeout=30,
    )
    with pytest.raises(httpx.HTTPStatusError):
        crt_forward_quotes._month("EURUSD", month)

    monkeypatch.setattr(crt_forward_quotes, "MAX_ARCHIVE_BYTES", 32)
    lying = _ChunkStream([b"a" * 20, b"b" * 20])
    _mock_client(
        monkeypatch,
        crt_forward_quotes,
        lambda req: httpx.Response(200, headers={"Content-Length": "4"}, stream=lying, request=req),
        expected_timeout=30,
    )
    with pytest.raises(ValueError, match="Invalid monthly archive size"):
        crt_forward_quotes._month("EURUSD", month)
    assert lying.closed


def test_midnight_exness_bounds_csv_decompression():
    month = date(2026, 12, 1)
    csv_body = (
        "Exness,Symbol,Timestamp,Bid,Ask\n"
        + "".join(
            f"exness,EURUSD,2026-12-01 00:00:{i:02d}.000Z,1.10000,1.10010\n"
            for i in range(40)
        )
    ).encode("utf-8")
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("Exness_EURUSD_2026_12.csv", csv_body)
    buf.seek(0)

    # Negative limit rejected
    with pytest.raises(ValueError, match="non-negative"):
        midnight_exness._BoundedStream(BytesIO(b""), -1)

    # Exact cap succeeds
    ms, bid, ask = midnight_exness.month_ticks(buf, "EURUSD", month, max_bytes=len(csv_body))
    assert len(ms) == 40 and bid[0] == 110000 and ask[0] == 110010

    # Forged/under-reported header cannot bypass _BoundedStream
    buf.seek(0)
    with ZipFile(buf, "r") as zf:
        with zf.open("Exness_EURUSD_2026_12.csv") as stream, midnight_exness._BoundedStream(stream, 128) as bounded:
            with pytest.raises(ValueError, match="decompression exceeds size limit"):
                bounded.read(1024)
            # Subsequent reads keep failing once exceeded
            with pytest.raises(ValueError, match="decompression exceeds size limit"):
                bounded.read(1)

    # Declared file_size above limit rejected immediately
    buf.seek(0)
    with pytest.raises(ValueError, match="Unexpected Exness monthly archive"):
        midnight_exness.month_ticks(buf, "EURUSD", month, max_bytes=128)
