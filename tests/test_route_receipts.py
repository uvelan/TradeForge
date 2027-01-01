"""The CI coverage observer must preserve responses and exclude interrupted handlers."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from scripts.research_route_receipts import Observer


def test_counts_only_complete_responses_and_never_copies_payload(tmp_path):
    ledger = Observer()
    route = SimpleNamespace(
        path="/api/health", endpoint=SimpleNamespace(__module__="research_backend.app.main", __name__="health")
    )
    messages = [
        {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]},
        {"type": "http.response.body", "body": b"test only", "more_body": True},
        {"type": "http.response.body", "body": b"private response"},
    ]
    captured = []

    async def send(message):
        captured.append(message)

    async def handler(route, scope, receive, send):
        for item in messages:
            await send(item)
        if scope.get("fail"):
            raise RuntimeError("Interrupted")

    async def replay():
        wrapped = ledger.wrap(handler)
        for mount in ("", "/research"):
            await wrapped(route, {"method": "GET", "root_path": mount}, None, send)
        with pytest.raises(RuntimeError):
            await wrapped(route, {"method": "GET", "fail": True}, None, send)
        await wrapped(route, {"method": "POST"}, None, send)

    asyncio.run(replay())
    assert captured == messages * 4
    target = tmp_path / "counts.json"
    ledger.save(target)
    report = target.read_text(encoding="utf8")
    rows = json.loads(report)
    assert len(rows) == 2 and {row[2] for row in rows} == {"direct", "mounted"}
    assert all(row[0] == "/research GET /research/api/health" and row[-1] == 1 for row in rows)
    assert "private response" not in report
