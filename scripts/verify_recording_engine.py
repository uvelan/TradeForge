"""Offline verification of market order versus recording order across two processes."""

import json
import os
import random
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = ["EURUSD", "GBPUSD", "FX#1", "FX+2", "FX.3", "FX-4", "FX_5", "QUIET"]
START = 1797033579123
END = START + 31 * 60_000


def populate():
    from research_backend.app import quote_recording as rec
    from research_backend.app import tick_capture, tick_history

    rng = random.Random(777)
    now = START
    with (
        patch.object(rec, "now_ms", lambda: now),
        patch.object(tick_capture, "time_ns", lambda: now * 1_000_000),
    ):
        key = rec.claim(rec.RecordingConfig(mode="TICKS", symbols=SYMBOLS, minutes=31))
        previous = []
        for i in range(62):
            now += 30_000
            window = tick_capture.next_window(key, now)
            rows = [r for r in previous if r.market_utc_ms >= window.start]
            for j, symbol in enumerate(SYMBOLS[:-1]):
                if j and (i + j) % 7 in (1, 2, 3):
                    continue
                stamps = {window.cursor, now - 1, *(rng.randrange(window.cursor, now) for _ in range(70))}
                if i and j == 0:
                    stamps.add(window.cursor - 1)
                for stamp in sorted(stamps):
                    ordinal = (
                        sum(r.symbol == symbol and r.market_utc_ms == stamp for r in rows)
                        if stamp < window.cursor
                        else 0
                    )
                    for order in (ordinal, ordinal + 1):
                        price = rng.randrange(99000, 125000) / 100000
                        rows.append(
                            tick_history.Tick(
                                symbol,
                                stamp,
                                stamp + 7200000,
                                now,
                                order,
                                price,
                                price + 0.0002,
                                0.0,
                                0,
                                0.0,
                                6,
                            )
                        )
            rows.sort(key=lambda row: row.market_utc_ms)
            running = tick_capture.commit(window, "fixture-only", rows)
            assert running == (i < 61)
            previous = rows
    return key


def inspect(client, key):
    from research_backend.app import db

    path = "/api/market/engine/sessions/" + key
    original = client.get("/api/market/recordings/" + key + "/download")
    original.raise_for_status()
    exported = original.content
    header, *rows = map(json.loads, exported.splitlines())
    assert header["recording"]["samples"] == len(rows) == 39692
    assert sum(r["late"] for r in rows) == 122
    archived = client.get(path + "/archive")
    archived.raise_for_status()
    assert archived.content == exported
    results = {}
    for position in [0, 1, 500, 3000, 20000, len(rows) - 1, len(rows)]:
        prefix = sorted(rows[:position], key=lambda r: (r["market_utc_ms"], r["ordinal"]))
        for frame, minutes in [("M1", 1), ("M5", 5), ("M15", 15), ("M30", 30), ("H1", 60), ("H4", 240)]:
            response = client.get(path + "/frame", params={"timeframe": frame, "position": position})
            response.raise_for_status()
            data = response.json()
            assert data["position"] == position and not data["coverage_verified"]
            assert [item["sequence"] for item in data["tape"]] == list(
                range(position, max(0, position - 12), -1)
            )
            assert [lane["symbol"] for lane in data["lanes"]] == SYMBOLS
            width = minutes * 60_000
            grouped = {}
            for row in prefix:
                stamp = row["market_utc_ms"]
                grouped.setdefault((row["symbol"], stamp - stamp % width), []).append(row)
            for lane in data["lanes"]:
                if position == len(rows):
                    assert [s["open_ms"] for s in lane["slots"]] == list(
                        range(START - START % width, END, width)
                    )
                assert lane["tick_count"] == sum(r["symbol"] == lane["symbol"] for r in prefix)
                for slot in lane["slots"]:
                    ticks = grouped.pop((lane["symbol"], slot["open_ms"]), [])
                    assert slot["tick_count"] == len(ticks)
                    assert slot["late_count"] == sum(r["late"] for r in ticks)
                    for side in ("bid", "ask"):
                        prices = [r[side] for r in ticks]
                        expected = (
                            {"open": prices[0], "high": max(prices), "low": min(prices), "close": prices[-1]}
                            if ticks
                            else None
                        )
                        assert slot[side] == expected
            assert not grouped
            results[f"{frame}/{position}"] = sha256(response.content).hexdigest()
    assert not db.rows("SELECT * FROM datasets") and not db.rows("SELECT * FROM plan_paper_events")
    return {
        "recording": key,
        "export_sha256": sha256(exported).hexdigest(),
        "checks": len(results),
        "frames_sha256": sha256(json.dumps(results, sort_keys=True).encode()).hexdigest(),
    }


def worker():
    sys.modules["MetaTrader5"] = None
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient

    from research_backend.app.main import app

    # Publish the synthetic clock windows before the app starts real-time
    # watchdogs. Keep archive creation and both readbacks under full lifespan.
    from research_backend.app import db
    writing = len(sys.argv) == 2
    if writing:
        db.initialize()
        key = populate()
    else:
        key = sys.argv[2]
    with TestClient(app, base_url="http://127.0.0.1") as client:
        if writing:
            client.post("/api/market/engine/sessions/" + key + "/archive").raise_for_status()
        print(json.dumps(inspect(client, key)))


def main():
    if not __debug__:
        raise SystemExit("Use Python without -O so verification assertions run")
    with TemporaryDirectory(prefix="tradeforge-recording-check-") as folder:
        env = {
            **os.environ,
            "TRADEFORGE_STORAGE": folder,
            "TRADEFORGE_DATA_DIR": str(Path(folder) / "research"),
        }

        def run(*args):
            output = subprocess.check_output(
                [sys.executable, __file__, "--worker", *args], env=env, cwd=ROOT, timeout=180
            )
            return json.loads(output.splitlines()[-1])

        before = run()
        after = run(before["recording"])
        assert after == before
        print(json.dumps({"before": before, "after": after, "ticks": 39692, "late": 122}, indent=2))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker()
    else:
        main()
