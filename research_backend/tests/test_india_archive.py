"""The broad archive can supply diagnostics only. Never change the ten-name control."""
import asyncio
from datetime import date
import gzip
import json

import pytest

from scripts import india_archive as archive, india_upstox as control

START = date(2022, 1, 1)
END = date(2022, 1, 31)
KEY = "NSE_EQ|INE238A01034"
STOCK = dict(segment="NSE_EQ", instrument_type="EQ", trading_symbol="AXISBANK",
             instrument_key=KEY, isin=KEY.split("|")[1])
FUT = dict(segment="NSE_FO", instrument_type="FUT", underlying_key=KEY)
BAR = ["2022-01-03T09:15:00+05:30", 101, 102, 100, 101, 123, 0]


def test_exact_snapshot_and_duplicate_refusal():
    assert list(archive.universe([STOCK, FUT, FUT])) == ["AXISBANK"]
    assert "AXISBANK" not in control.LISTINGS
    for rows in ([FUT], [STOCK, STOCK, FUT], [dict(STOCK, isin="INE397D01024"), FUT]):
        with pytest.raises(ValueError):
            archive.universe(rows)


@pytest.mark.parametrize("rows", [[BAR, BAR], [["2022-02-01T09:15:00+05:30", *BAR[1:]]],
                                  [["2022-01-03T09:15:01+05:30", *BAR[1:]]],
                                  [["2022-01-03T09:15:00", *BAR[1:]]], [[*BAR[:-2], True, 0]]])
def test_invalid_candle_rejected(rows):
    with pytest.raises(ValueError):
        archive.inspect(rows, START, END, "minutes")


def test_empty_and_contradictory_candles_cannot_pass():
    assert archive.inspect([], START, END, "minutes")["state"] == "empty"
    wrong = [BAR[0], 110, *BAR[2:]]
    assert archive.inspect([wrong], START, END, "minutes")["quarantine"] == ["2022-01-03"]


def test_grid_gaps_cannot_be_filled_by_post_close_bars():
    from collections import Counter

    grid = Counter()
    rows = [[f"2022-01-03T09:{minute}:00+05:30", *BAR[1:]] for minute in range(15, 30)]
    rows.append(["2022-01-03T15:39:00+05:30", *BAR[1:]])
    archive.inspect(rows, START, END, "minutes", grid)
    assert grid["days_with_15_positive_opening_minutes"] == 1
    assert grid["regular_grid_gaps"] == 360
    assert grid["outside_regular_hours"] == 1
    assert grid["days_with_375_minutes"] == 0


def test_short_session_preserves_raw_quality_and_has_no_full_day_grid():
    from collections import Counter

    quality = Counter()
    rows = [["2024-11-01T18:00:00+05:30", 110, *BAR[2:]],
            ["2024-11-04T09:15:00+05:30", *BAR[1:]]]
    result = archive.inspect(rows, date(2024, 11, 1), date(2024, 11, 4), "minutes", quality)
    assert result["quarantine"] == ["2024-11-01"]
    assert quality["listing_days_with_bars"] == 2
    assert quality["special_session_days"] == 1
    assert quality["regular_grid_gaps"] == 374
    assert quality["outside_regular_hours"] == 0


def test_verify_cache_before_reuse(tmp_path):
    asset = archive.universe([STOCK, FUT])["AXISBANK"]
    path = tmp_path/"page.json.gz"
    calls = []

    async def request(url):
        calls.append(url)
        return [BAR]

    async def run():
        return await archive.page(path, asset, START, END, "minutes", request)

    first = asyncio.run(run())
    assert asyncio.run(run()) == first
    assert len(calls) == 1 and "NSE_EQ%7CINE238A01034/minutes/1/2022-01-31/2022-01-01" in calls[0]
    packet = json.loads(gzip.decompress(path.read_bytes()))
    packet["data"]["candles"][0][1] = 99
    path.write_bytes(gzip.compress(control.encode(packet)))
    with pytest.raises(ValueError):
        asyncio.run(run())
    assert len(calls) == 1


def test_pacing_survives_restart_and_rolling_window(tmp_path):
    log = tmp_path/"requests.log"
    log.write_text("".join(f"{1000 + n/2}\n" for n in range(1900)))
    budget = archive.Requests(tmp_path)
    assert budget.delay(2000) == 801
    assert budget.delay(2801) == 0
    with pytest.raises(ValueError, match="clock"):
        budget.delay(1949)
    assert archive.Requests(tmp_path).delay(1950) == 851


def test_transient_failures_consume_budget_and_access_denial_stops(tmp_path, monkeypatch):
    now = [100.]
    results = [429, 502, [BAR], 403]

    async def fetch(url, *, public):
        assert public
        result = results.pop(0)
        if isinstance(result, int):
            raise control.HTTPException(result, "test")
        return {"candles": result}

    async def sleep(amount):
        now[0] += amount + .01

    monkeypatch.setattr(control.sources, "fetch", fetch)
    monkeypatch.setattr(archive.time, "time", lambda: now[0])
    monkeypatch.setattr(asyncio, "sleep", sleep)
    request = archive.Requests(tmp_path)
    assert asyncio.run(request("/v3/historical-candle/test")) == [BAR]
    assert now[0] > 160
    with pytest.raises(control.HTTPException) as exc:
        asyncio.run(request("/v3/historical-candle/test"))
    assert exc.value.status_code == 403
    assert len(archive.Requests(tmp_path).times) == 4


def test_incremental_offline_replay_and_receipt_drift(tmp_path, monkeypatch):
    snapshot = tmp_path/"nse.gz"
    snapshot.write_bytes(gzip.compress(control.encode([STOCK, FUT])))
    root = tmp_path/"archive"
    calls = []

    async def request(self, url):
        calls.append(url)
        if "/days/" in url:
            return [[f"2022-01-{d}T00:00:00+05:30", *BAR[1:]] for d in ("03", "04")]
        return [BAR]

    monkeypatch.setattr(archive.Requests, "__call__", request)
    for mode in ["daily", "collect", "collect", "verify"]:
        asyncio.run(archive.collect(root, snapshot, START, END, mode))
    assert len(calls) == 2
    totals = json.loads((root/"complete.json").read_bytes())
    assert totals["daily_only"] == 1 and totals["training_allowed"] is False
    receipt = root/"reports/2022-01-01.json"
    assert json.loads(receipt.read_bytes())["AXISBANK"]["daily_only"] == ["2022-01-04"]
    receipt.write_text("{}")
    with pytest.raises(ValueError, match="Monthly receipt"):
        asyncio.run(archive.collect(root, snapshot, START, END, "verify"))
    with pytest.raises(ValueError, match="identity"):
        asyncio.run(archive.collect(root, snapshot, START, date(2022, 2, 1), "collect"))
    assert len(calls) == 2


def test_wrong_or_changed_legacy_receipt_is_never_adopted(tmp_path):
    asset = control.sources.Stock(venue="NSE", symbol="ITC", isin=control.LISTINGS["ITC"])
    path = tmp_path/"raw"/"NSE"/f"ITC-{START}-{END}.json.gz"
    data = dict(key=asset.key, symbol=asset.symbol, start=str(START), end=str(END), candles=[BAR])
    digest = archive.sha256(control.encode(data)).hexdigest()
    archive.atomic(path, gzip.compress(control.encode(dict(data=data, digest=digest))))
    manifest = tmp_path/"walk-2022/dataset/NSE-2022.json"
    archive.atomic(manifest, control.encode(dict(venue="NSE", receipts={path.name:digest})))
    assert archive.legacy_page(tmp_path, asset, START, END)["benchmark"]
    archive.atomic(manifest, control.encode(dict(venue="NSE", receipts={path.name:"wrong"})))
    with pytest.raises(ValueError, match="receipt"):
        archive.legacy_page(tmp_path, asset, START, END)


def test_broken_download_never_replaces_a_page(tmp_path):
    stock = archive.universe([STOCK, FUT])["AXISBANK"]
    path = tmp_path/"page.json.gz"

    async def invalid(url):
        return [BAR, BAR]

    with pytest.raises(ValueError):
        asyncio.run(archive.page(path, stock, START, END, "minutes", invalid))
    assert not path.exists()
    assert asyncio.run(archive.page(path, stock, START, END, "minutes", None)) == {"state":"missing"}
