# research_backend/tests/test_overnight_exports.py
import copy, csv, io, json, unittest
from pathlib import Path
from scripts.overnight_exports import export

R1, R2 = "a" * 64, "b" * 64
_tc = unittest.TestCase()


def _bars():
    return [{"open": 100, "high": 105, "low": 98, "close": 103}, {"open": 103, "high": 106, "low": 101, "close": 102}, {"open": 104, "high": 109, "low": 103, "close": 108}]


def _session():
    return {
        "status": "STOPPED", "reconciled": True, "version": 3, "diagnostic_only": True, "order_authority": False, "started_ms": 1000, "updated_ms": 5000,
        "books": {
            "A": {"actions": [{"action": "RESERVE", "setup_id": R1, "result": {"status": "RESERVED", "reservation": "res-1"}}, {"action":"FILL","at":4200,"data":{"reservation":"res-1","fill_id":"exit-1"},"result":{"status":"CLOSED"}}], "state": {"episodes": [{"reservation": "res-1", "final_fill":"exit-1","closed_ms": 4000, "native_net": -250, "note": "SECRET_EP"}]}},
            "B": {"actions": [{"action": "RESERVE", "setup_id": R2, "result": {"status": "RESERVED", "reservation": "res-2"}}], "state": {"episodes": [{"reservation": "res-2", "closed_ms": 4500, "native_net": 900}]}},
        },
        "reviews": {
            R2: {"at": 2100, "note": "SECRET_REV", "facts": {"symbol": "GBPUSD", "side": "SELL", "close_ms": 2000, "quote_ms": 2050, "bid": 1.25, "ask": 1.2502, "low": 1.24, "high": 1.26, "spread": 0.0002, "bars": _bars(), "note": "SECRET_FACT"}, "ml": {"finished_ms": 2190, "verdict": "PASS", "reason": "EDGE_OK", "note": "SECRET_ML"}},
            R1: {"at": 1500, "facts": {"symbol": "EURUSD", "side": "BUY", "close_ms": 1400, "quote_ms": 1450, "bid": 1.1, "ask": 1.1001, "low": 1.09, "high": 1.11, "spread": 0.0001, "bars": _bars()}, "gemma": {"finished_ms": 1580, "verdict": "SKIP", "reason": "WIDE_SPREAD", "reasoning": "PRIVATE_COT"}},
        },
    }


def test_export_contract_and_determinism(tmp_path: Path):
    s1 = _session()
    s2 = {**s1, "reviews": dict(reversed(list(s1["reviews"].items())))}
    m1, m2 = export(s1, tmp_path / "o1"), export(s2, tmp_path / "o2")
    _tc.assertEqual(m1, m2)
    _tc.assertEqual(json.loads(json.dumps(m1)), m1)
    _tc.assertTrue(m1["diagnostic_only"] and not m1["order_authority"] and not m1["engine_executed"])
    _tc.assertEqual(m1["counts"], {"reviews": 2, "qlib_rows": 2, "labeled_rows": 1, "unlabeled_rows": 1, "evidence_rows": 2, "quote_rows": 2})
    rows = list(csv.DictReader(io.StringIO((tmp_path / "o1/qlib_features.csv").read_text("utf-8"))))
    _tc.assertEqual([r["label"] for r in rows], ["-250", ""])
    _tc.assertEqual(rows[0]["signed_impulse"], "8")
    _tc.assertEqual(rows[1]["signed_impulse"], "-8")
    _tc.assertEqual(rows[0]["label_available_at"], "1970-01-01T00:00:04.200Z")
    quotes = list(csv.DictReader(io.StringIO((tmp_path / "o1/nautilus_quotes.csv").read_text("utf-8"))))
    _tc.assertNotIn("volume", quotes[0])
    _tc.assertEqual(quotes[0]["quote_kind"], "sampled_observation")
    for name in ("qlib_features.csv", "trading_agents_evidence.jsonl", "nautilus_quotes.csv", "manifest.json"):
        _tc.assertEqual((tmp_path / "o1" / name).read_bytes(), (tmp_path / "o2" / name).read_bytes())


def test_privacy_and_no_raw_ids(tmp_path: Path):
    out = tmp_path / "priv"
    export(_session(), out)
    all_text = "\n".join((out / n).read_text("utf-8") for n in ("qlib_features.csv", "trading_agents_evidence.jsonl", "nautilus_quotes.csv", "manifest.json"))
    for secret in ("SECRET_EP", "SECRET_REV", "SECRET_FACT", "SECRET_ML", "PRIVATE_COT", "res-1", "res-2"):
        _tc.assertNotIn(secret, all_text)
    for n in ("qlib_features.csv", "nautilus_quotes.csv", "manifest.json"):
        txt = (out / n).read_text("utf-8")
        _tc.assertNotIn(R1, txt)
        _tc.assertNotIn(R2, txt)
    ev = [json.loads(line) for line in (out / "trading_agents_evidence.jsonl").read_text("utf-8").splitlines()]
    _tc.assertEqual(ev[0]["reviewers"], {"gemma": {"finished_at": "1970-01-01T00:00:01.580Z", "reason": "WIDE_SPREAD"}})


def test_adverse_inputs_and_folder_guard(tmp_path: Path):
    cases = [
        lambda s: s.update(status="MONITORING"),
        lambda s: s.update(reconciled=False),
        lambda s: s["books"]["A"]["state"].update(unsettled={"u": {}}),
        lambda s: s["books"]["B"]["state"].update(pending={"p": {}}),
        lambda s: s.__setitem__("version", 2),
        lambda s: s.__setitem__("order_authority", True),
        lambda s: s["reviews"][R1]["facts"].__setitem__("symbol", "USDJPY"),
        lambda s: s["reviews"][R1]["facts"].__setitem__("quote_ms", 1300),
        lambda s: s["reviews"][R1]["gemma"].__setitem__("reason", "=CMD()"),
        lambda s: s["reviews"][R1]["gemma"].__setitem__("reason", "private note"),
        lambda s: s["books"]["A"]["state"]["episodes"][0].__setitem__("closed_ms", 1499),
        lambda s: s["books"]["A"]["state"]["episodes"][0].__setitem__("native_net", True),
        lambda s: s["books"]["A"]["actions"][0]["result"].__setitem__("reservation", "+BAD"),
        lambda s: s["reviews"][R1]["facts"].__setitem__("ask", 1.0),
        lambda s: s["reviews"].__setitem__("Z" * 64, copy.deepcopy(s["reviews"][R1])),
    ]
    for i, mutate in enumerate(cases):
        s = _session()
        mutate(s)
        dest = tmp_path / f"bad_{i}"
        with _tc.assertRaises(ValueError):
            export(s, dest)
        _tc.assertFalse(dest.exists())
    existing = tmp_path / "exists"
    existing.mkdir()
    with _tc.assertRaises(ValueError):
        export(_session(), existing)
