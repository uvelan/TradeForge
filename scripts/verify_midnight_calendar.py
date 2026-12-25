"""Compare frozen historical strict ledger intervals against actual HTTP replay responses."""
import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

CASES = [
    ("unknown-week", "GBPUSD", "2025-12-01T08:00:00", "UNKNOWN_CALENDAR"),
    ("pre-publication", "GBPUSD", "2025-12-02T06:46:20", "UNKNOWN_CALENDAR"),
    ("publication", "GBPUSD", "2025-12-02T06:46:21", "PASS"),
    ("rewind-one-second", "GBPUSD", "2025-12-02T06:46:20", "UNKNOWN_CALENDAR"),
    ("gbp-gdp", "GBPUSD", "2026-01-15T07:03:00", "NEWS_BLACKOUT"),
    ("aud-same-candle", "AUDUSD", "2026-01-15T07:03:00", "PASS"),
    ("gbp-right-boundary", "GBPUSD", "2026-01-15T07:30:00", "NEWS_BLACKOUT"),
    ("gbp-after-boundary", "GBPUSD", "2026-01-15T07:33:00", "PASS"),
    ("reference-short-gbp", "GBPUSD", "2026-06-12T06:30:00", "NEWS_BLACKOUT"),
    ("reference-after-boundary", "GBPUSD", "2026-06-12T06:30:01", "PASS"),
    ("reference-both-aud-directions", "AUDUSD", "2026-06-12T06:30:00", "PASS"),
]


def verify(quotes, calendar_dir, result, output):
    with TemporaryDirectory() as tmp:
        os.environ.update(TRADEFORGE_STORAGE=tmp, TRADEFORGE_DATA_DIR=str(Path(tmp)/"research"),
                          TRADEFORGE_MIDNIGHT_QUOTES=str(quotes.resolve()), TRADEFORGE_MIDNIGHT_CALENDARS=str(calendar_dir.resolve()))
        from fastapi.testclient import TestClient
        from tradeforge.api import app

        receipt = json.loads((result/"receipt.json").read_bytes())
        sessions = {r["session"]:r for line in (result/"sessions.jsonl").read_bytes().splitlines()
                    if (r:=json.loads(line))["variant"]=="strict"}
        with TestClient(app, base_url="http://127.0.0.1") as client:
            def get(url, **params):
                response = client.get(url, params=params)
                response.raise_for_status()
                return response.json()

            evidence = []
            for name, symbol, iso, expected in CASES:
                at = int(datetime.fromisoformat(iso).replace(tzinfo=UTC).timestamp())
                session = f"{symbol}/{iso[:10]}/strict"
                path = "/research/api/midnight/" + session
                now = get(path, at=at, run=receipt["run"]["id"])
                legacy = get(path, at=at)["calendar_status"]["status"]
                interval = next((w for w in sessions[session]["calendar_windows"] if w["start"]<=at<w["end"]), None)
                actual = now["calendar_status"]
                assert actual["status"] == expected, (name, actual)
                assert legacy == "UNKNOWN_CALENDAR" and now["run"] == receipt["run"]
                # For a pre-02:00 NY cutoff the chart allows inspection before the scheduled trading interval.
                if interval:
                    assert actual["status"] == interval["status"] and actual["covered"] == interval["covered"], name
                evidence.append(dict(case=name, session=session, cutoff=at, expected=expected, calendar=actual,
                                     legacy=legacy, cli_interval=interval, replay=f"/?midnight={session}&at={at}&run={receipt['run']['id']}"))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes((json.dumps(evidence, sort_keys=True, indent=2) + "\n").encode())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("quotes", "calendar_dir", "result", "output"):
        p.add_argument(key, type=Path)
    verify(**vars(p.parse_args()))
