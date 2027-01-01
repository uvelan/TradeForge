"""Public-fixture CI coverage only. Never store requests, parameter values, raw responses or runtime paths."""

import csv
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from threading import Lock
from unittest.mock import patch

import pytest
from fastapi.routing import APIRoute, _get_scope_effective_route_context

from scripts.verify_independence import REFERENCE

MEDIA = {"application/json", "application/zip", "text/plain", "text/csv", "text/markdown", "text/event-stream"}


def index():
    with (REFERENCE / "operations.csv").open(encoding="utf8", newline="") as source:
        return {
            (row["Operation"].split()[1], row["Operation"].split()[2].removeprefix("/research"), row["Handler"]): row[
                "Operation"
            ]
            for row in csv.DictReader(source)
        }


class Observer:
    def __init__(self):
        self.routes = index()
        if len(self.routes) != 524:
            raise ValueError("Non-unique operation register")
        self.counts = Counter()
        self.lock = Lock()

    def wrap(self, handle):
        async def record(route, scope, receive, send):
            effective = _get_scope_effective_route_context(scope)
            path = effective.path if effective is not None and effective.original_route is route else route.path
            endpoint = route.endpoint
            module = getattr(endpoint, "__module__", "") or ""
            handler = module.replace(".", "/") + ".py::" + getattr(endpoint, "__name__", "")
            key = self.routes.get((scope["method"], path, handler))
            if key is None:
                return await handle(route, scope, receive, send)

            mount = scope.get("root_path", "")
            transport = "mounted" if mount == "/research" else ("direct" if not mount else "other")
            code, media, final = None, "other", False
            body = hashlib.sha256()

            async def observe(message):
                nonlocal code, media, final
                if message["type"] == "http.response.start":
                    code = message["status"]
                    raw = dict(message.get("headers", ())).get(b"content-type", b"")
                    name = raw.split(b";")[0].decode("ascii", "replace").lower()
                    media = name if name in MEDIA else "other"
                elif message["type"] == "http.response.body":
                    body.update(message.get("body", b""))
                    final = not message.get("more_body", False)
                await send(message)

            await handle(route, scope, receive, observe)
            if final and code is not None:
                with self.lock:
                    self.counts[key, code, transport, media, body.hexdigest()] += 1

        return record

    def save(self, target):
        rows = [[*key, value] for key, value in sorted(self.counts.items())]
        target.write_text(json.dumps(rows), encoding="utf8")
        successful = {key for key, code, *_ in rows if 200 <= code < 300}
        # Aggregate independent shards without disclosing any request or response content.
        print(
            "Public CI handler 2xx indices",
            json.dumps([i for i, name in enumerate(sorted(self.routes.values())) if name in successful]),
        )


def pytest_configure(config):
    if os.environ.get("GITHUB_ACTIONS") != "true" or config.option.collectonly:
        return
    target = Path(os.environ["TF_COLLECTION"]).with_name("route-observations.json")
    ledger = Observer()
    hook = patch.object(APIRoute, "handle", ledger.wrap(APIRoute.handle))
    hook.start()
    config._tradeforge_observation = (ledger, target)
    config.add_cleanup(hook.stop)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    result = yield
    observation = getattr(session.config, "_tradeforge_observation", None)
    if observation and not exitstatus and not session.exitstatus:
        ledger, target = observation
        ledger.save(target)
    return result
