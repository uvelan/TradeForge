"""Read verified monthly Exness tick files for the historical retest experiment."""

import hashlib
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from scripts import fx_retest_learning as fx


def sessions(path, symbol, month, digest):
    """Yield UTC weekday tapes or a missing-day marker. No market or account access."""
    name = f"{symbol}_Raw_Spread"
    period = pd.Period(month, freq="M")
    if symbol not in fx.PAIRS or str(period) != month:
        raise ValueError("Invalid symbol or month")
    expected = f"Exness_{name}_{month.replace('-', '_')}.csv"
    with Path(path).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Changed tick history")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            if archive.namelist() != [expected] or archive.getinfo(expected).file_size > 1024**3:
                raise ValueError("Unexpected tick archive")
            with archive.open(expected) as f:
                r = pd.read_csv(f, usecols=["Symbol", "Timestamp", "Bid", "Ask"], engine="pyarrow")
    if r.empty or r.isna().any().any() or not r.Symbol.eq(name).all():
        raise ValueError("Invalid symbol or missing observation")
    times = pd.to_datetime(r.Timestamp, utc=True)
    t = times.to_numpy(dtype="datetime64[ms]").astype(np.int64)
    if not np.array_equal(times.to_numpy(dtype="datetime64[ns]"), t.astype("datetime64[ms]")):
        raise ValueError("Sub-millisecond quote time")
    prices = r[["Bid", "Ask"]].to_numpy(dtype=float) * 100000
    if (
        not np.isfinite(prices).all()
        or (np.abs(prices - np.rint(prices)) > 1e-6).any()
        or np.any(prices <= 0)
        or np.any(prices > 1e8)
        or (prices[:, 1] < prices[:, 0]).any()
        or np.any(np.diff(t) < 0)
        or times.iloc[0].strftime("%Y-%m") != month
        or times.iloc[-1].strftime("%Y-%m") != month
    ):
        raise ValueError("Invalid price, period or tick order")
    b, a = np.rint(prices).astype(np.int64).T
    for day in pd.date_range(period.start_time, period.end_time, freq="B"):
        start = int(day.as_unit("ms").asm8.astype(np.int64))
        i, j = t.searchsorted([start, start + 86400000])
        yield str(day.date()), (t[i:j], b[i:j], a[i:j]) if j > i else None


def month_rows(folder, month, receipts, delays=(250,)):
    """Coverage assessment precedes research. Missing or incomplete dates stay explicit."""
    if (
        not delays
        or len(set(delays)) != len(delays)
        or any(type(d) is not int or d not in (250, 500, 1000) for d in delays)
    ):
        raise ValueError("Invalid delays")
    rows = {delay: [] for delay in delays}
    coverage = {}
    for s in fx.PAIRS:
        file = f"Exness_{s}_Raw_Spread_{month.replace('-', '_')}.zip"
        for d, tape in sessions(folder / file, s, month, receipts[file]):
            key = f"{s}/{d}"
            if tape is None:
                coverage[key] = "missing"
                continue
            try:
                events = fx.events(s, d, *tape, 250, strict_cost=True)
            except ValueError as error:
                if str(error) != "Incomplete FX session":
                    raise
                coverage[key] = "incomplete"
                continue
            coverage[key] = "events" if events else "empty"
            for delay in delays:
                other = events if delay == 250 else fx.events(s, d, *tape, delay, strict_cost=True)
                if len(events) != len(other) or any(
                    (a.minute, a.features, a.quality) != (b.minute, b.features, b.quality)
                    for a, b in zip(events, other, strict=True)
                ):
                    raise ValueError("Execution delay changed the signal")
                rows[delay].extend(other)
    return rows, coverage
