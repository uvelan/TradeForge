"""Offline checks for independent tick ingestion and broker-bound Midnight replay."""
from datetime import date
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from research_backend.app import midnight_history as history
from scripts.midnight_compare import compare
from scripts.midnight_exness import build_month, month_ticks
from scripts.midnight_strategy_fixture import write_fixture

DAY = date(2026, 6, 8)
FIRST = DAY.replace(day=1)
HEADER = "Exness,Symbol,Timestamp,Bid,Ask\n"
ROW = "exness,AUDUSD,2026-06-08 05:00:00.021Z,0.68101,0.68112\n"


def archive(path, rows=ROW):
    file = path / "Exness_AUDUSD_2026_06.zip"
    with ZipFile(file, "w") as z:
        z.writestr(file.stem + ".csv", HEADER + rows)
    metadata = dict(digest=sha256(file.read_bytes()).hexdigest(), ts="2026-12-16T00:00:00Z",
                    url="https://ticks.ex2archive.com/ticks/AUDUSD/2026/06/" + file.name)
    (path / (file.name + ".json")).write_text(json.dumps(metadata))
    return file


def test_preserves_both_quotes_and_equal_timestamp_updates(tmp_path):
    file = archive(tmp_path, ROW + ROW.replace("68112", "68113"))
    ms, bid, ask = month_ticks(file, "AUDUSD", FIRST)
    assert ms[0] == ms[1] and ms[0] % 60000 == 21
    assert list(bid) == [68101, 68101] and list(ask) == [68112, 68113]
    source, rows = build_month(tmp_path, tmp_path, "AUDUSD", FIRST, DAY, DAY.replace(day=9))
    assert rows[0]["rows"] == 2 and rows[0]["source_sha256"] == source["sha256"]
    assert "error" in rows[1] and "file" not in rows[1]
    file.write_bytes(b"modified")
    with pytest.raises(ValueError, match="checksum"):
        build_month(tmp_path, tmp_path, "AUDUSD", FIRST, DAY, DAY)


@pytest.mark.parametrize("rows", [
    ROW.replace("AUDUSD", "GBPUSD"), ROW.replace("exness", "other"),
    ROW.replace("68112", "68100"), ROW.replace("68101", "681011"),
    ROW.replace("06-08", "07-01"), ROW + ROW.replace(".021Z", ".020Z"),
    ROW.replace(".021Z", ".021"),
])
def test_inconsistent_tick_sources_are_rejected(tmp_path, rows):
    with pytest.raises(ValueError):
        month_ticks(archive(tmp_path, rows), "AUDUSD", FIRST)


def test_broker_comparison_binds_manifest_and_preserves_rules(client, monkeypatch, tmp_path):
    monkeypatch.setattr(history, "HISTORY", tmp_path)
    runs = {}
    for folder, feed in (("brokers-mt5", history.DEMO), ("exness", history.EXNESS)):
        base = tmp_path / folder
        manifest = write_fixture(base)
        doc = json.loads(manifest.read_bytes())
        doc["partitions"].append(dict(symbol="AUDUSD", day=str(DAY), error="no ticks"))
        if feed == history.EXNESS:
            doc.update(feed=feed, broker_clock="UTC", basis="bid/ask integer 1e-5", sources=[])
            for part in doc["partitions"]:
                part["source_sha256"] = "a" * 64
                doc["sources"].append(dict(symbol=part["symbol"], month="2026-06", sha256="a" * 64))
        manifest.write_text(json.dumps(doc))
        (base / "calendar.json").write_text(json.dumps(dict(schema=1, taxonomy="test",
                                                             sources=[], events=[], coverage=[])))
        out = base / "comparison-v4"
        compare(base, out, DAY, DAY)
        runs[feed] = json.loads((out / "receipt.json").read_bytes())["pins"]
        for name in ("sessions.jsonl", "candidates.jsonl"):
            assert all(json.loads(l)["feed"] == feed for l in (out / name).read_bytes().splitlines())
    for variant in history.VARIANTS:
        a, b = (runs[f][variant] for f in (history.DEMO, history.EXNESS))
        assert a["id"] != b["id"] and a["calendar_sha256"] == b["calendar_sha256"]
        assert a["rules_sha256"] == b["rules_sha256"]
        response = client.get(f"/api/midnight/GBPUSD/{DAY}/{variant}", params={"run": b["id"]})
        assert response.status_code == 200 and response.json()["feed"] == history.EXNESS
    doc["partitions"][0]["source_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="matching monthly"):
        history.comparison_feed(doc)
    doc["feed"] = "unknown"
    with pytest.raises(ValueError, match="Unsupported"):
        history.comparison_feed(doc)
