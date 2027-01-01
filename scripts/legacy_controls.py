"""Exercise disabled local controls. No broker, credential vault, scheduled job or worker is used."""

import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch


async def exercise(check, stamp):
    from research_backend.app import db, domain, event_credentials, main
    from research_backend.app.markets import daily_workspace, data_center, kite_store, providers, rolling

    async def visit(route, **kw):
        return await check("markets/" + route, **{"label": "disabled", **kw})

    async def inline(fn, *args):
        return fn(*args)

    root = Path(os.environ["TRADEFORGE_STORAGE"]) / "synthetic-inventory"
    worker = SimpleNamespace(health="OFF")
    observer = rolling.Observer()
    with (
        patch.object(domain, "utc_now", return_value=stamp),
        patch.object(db, "utc_now", return_value=stamp),
        patch.object(providers, "now", return_value=1767325800000),
        patch.object(providers, "env", return_value=""),
        patch.object(data_center, "ROOT", root),
        patch.object(data_center, "policy", root / "schedule.json"),
        patch.object(data_center, "india_job", root / "india.json"),
        patch.object(data_center, "state", root / "collector.json"),
        patch.object(data_center.mnq_archive, "STORE", root / "empty.db"),
        patch.object(data_center, "window", return_value=(date(2025, 1, 1), date(2025, 2, 28))),
        patch.object(daily_workspace, "version", side_effect=daily_workspace.PackageNotFoundError),
        patch.object(event_credentials, "path", return_value=None),
        patch.object(kite_store, "path", return_value=None),
        patch.object(kite_store, "forget") as forget,
        patch.object(main.app.state, "paper_worker", worker, create=True),
        patch.object(main.app.state, "rolling", observer, create=True),
        patch.object(rolling, "owned_thread", side_effect=inline),
    ):
        await visit("daily/status", query="?venue=NSE")
        await visit("events/mobile")
        await visit("kite/status")
        await visit("upstox/status")
        await visit("kite/disconnect", body={})
        await visit("kite/forget", body={})
        await visit("upstox/forget", body={})
        if forget.call_args_list != [call(), call(upstox=True)]:
            raise AssertionError("Unexpected storage request")
        await visit("surveillance", query="?enabled=false", body={})
        await visit("data-center/schedule", body={"enabled": False})
        await visit("data-center/search-schedule", body={"enabled": False})
        await visit("data-center")
        snapshot = await visit("rolling")
        if snapshot["enabled"] or observer.tasks:
            raise AssertionError("Rolling collection must stay disabled")
        activation = await visit("activation")
        controls = await visit("paper-controls")
        if activation["enabled"] or controls["state"] != "OFF":
            raise AssertionError("Expected disabled fixture")
        await visit("activation", body=dict(action="DISABLE", revision=activation["revision"]), status=409)
        await visit("paper-controls", body=dict(action="PAUSE", revision=controls["revision"]), status=409)
        await visit("paper/emergency", body={})
        await visit("paper/lock")
        await visit("paper/reset", body={})
