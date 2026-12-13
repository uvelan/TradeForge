"""Short controlled windows in non-overlapping verified BI5 imports."""

from datetime import UTC, datetime
from uuid import uuid4

from research_backend.app import portfolio_store as store
from research_backend.app.portfolio_risk import Command, Session
from research_backend.tests.portfolio_fixture import BARS, LIMITS, install


def window(hour, flat=False):
    day = datetime(2025, 1, 9, hour, tzinfo=UTC)
    ticks = [
        (i * 60000 + j * 15000, 110000 if flat else bid, 10)
        for i, bar in enumerate(BARS)
        for j, bid in enumerate(bar)
    ]
    install(day=day, ticks=ticks)
    start = int(day.timestamp()) * 1000
    config = Session(
        name=f"Lab window {hour}",
        command_id=uuid4().hex,
        symbols=["EURUSD"],
        start_ms=start,
        end_ms=start + 750000,
        limits=LIMITS,
    )
    key = store.create(config)["id"]
    for rev in range(13):
        store.execute(key, Command(command_id=uuid4().hex, revision=rev, action="ADVANCE", seconds=60))
    return key
