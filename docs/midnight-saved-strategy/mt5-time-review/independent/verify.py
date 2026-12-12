"""Check the independent receipts with the standard library. Run without -O."""
import json
from datetime import datetime
from pathlib import Path

base = Path(__file__).resolve().parent
before, after = [json.loads((base / f"ind-clock-{tag}-61.json").read_text(encoding="utf-8"))
                 for tag in ("before", "after")]
assert before["sha"] == "2fecf9ea89387b6cd7d704557212fb00baf1f310"
assert after["sha"] == "97f8b2385924b564fe6969dec0114e52c8842d5b"
assert len(before["smt"]) == len(after["smt"]) == 3
for old, new in zip(before["smt"], after["smt"]):
    known = new["server"] == "mt5:MetaQuotes-Demo"
    expected = new["utc"] if known else None
    assert new["key"] == old["key"] and new["duplicate_count"] == 0
    assert len(new["first"]) == len(new["durable"]) == 1
    assert new["utc_filter_status"] == ["SMT_CONFIRMED"]
    if known:
        assert old["event"]["available_at"] == new["native"] != expected
        assert old["utc_filter_status"] == []
    for row in [new["event"], *new["first"], *new["durable"], new["monitor"]]:
        assert row["event_key"] == new["key"]
        assert row["clock_domain"] == "MT5_BROKER_LABEL"
        assert row["confirmed_at"] == new["native"]
        assert row["confirmation_bar_time"] == new["marker"] == new["native"] - 60
        assert row["confirmed_at_utc"] == row["available_at"] == expected
        assert row["observed_at_utc"] == new["observed"] == new["utc"] + 9
        assert row["chart_times_utc"][str(new["marker"])] == (expected - 60 if known else None)
        if not known:
            assert all(v is None for v in row["chart_times_utc"].values())
assert after["legacy"]["original_preserved"] is True
assert after["legacy"]["read"]["confirmed_at_utc"] == after["smt"][0]["utc"]
assert before["archive"] == after["archive"]
assert after["archive"]["replay_payload_sha256"] == "91098d75a25efcd801b5c3618475bf13d0bec5f03ecf853cad21922c5e94caf5"

assert len(before["midnight"]) == len(after["midnight"]) == 18
for old, new in zip(before["midnight"], after["midnight"]):
    case, source, cutoff = new["case"], new["source"], new["cutoff"]
    full, cropped = new["full"]["last"], new["cropped"]["last"]
    if case == "overlap":
        assert old["cropped"]["last"] is None and "HISTORY_UNAVAILABLE" in old["cropped"]["warnings"]
        assert new["reads"] == [[source, source + 60]]
        assert full == cropped == dict(value=1.41329, time=source + 600, reference_start=source,
                                       available_at=new["expected_close"], status="confirmed")
    elif case == "opening_close":
        assert full == cropped and full["available_at"] == cutoff and full["value"] == 1.41329
    else:
        assert cropped is None
        if case in ("deferred", "early"):
            assert full is None
        if case == "wrong_basis":
            assert "SOURCE_MISMATCH" in new["cropped"]["warnings"]
    assert all(r == [source, source + 60] for r in new["reads"])

assert len(before["quotes"]) == len(after["quotes"]) == 9
for old, new in zip(before["quotes"], after["quotes"]):
    day = new["label"][:10]
    reason = {"2026-10-25": "AMBIGUOUS_MT5_BROKER_TIME",
              "2026-03-29": "NONEXISTENT_MT5_BROKER_TIME"}.get(day)
    if reason:
        assert old["route"]["status"] == 200 and old["out"]["stale"] is False
        assert new["route"]["status"] == 503
        assert reason in new["out"]["unavailable"] and reason in new["monitor"]
        assert reason in new["route"]["body"]["detail"]
    else:
        assert new["route"]["status"] == 200
        for result in [new["route"]["body"], new["out"]]:
            assert datetime.fromisoformat(result["as_of"]) == datetime.fromisoformat(new["receipt"] + "+00:00")
            assert result["stale"] == (new["shift"] > 30 or new["shift"] < -5)
            assert result["synthetic"] is False
print("PASS: three SMT captures, legacy readback, replay identity, 18 Midnight cases, nine quote cases")
