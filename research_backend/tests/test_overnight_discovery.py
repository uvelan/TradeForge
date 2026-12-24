# research_backend/tests/test_overnight_discovery.py
import json, unittest
from scripts.overnight_discovery import PAIRS, STRESS_CENTS, discover

_DOJI = {"open": 100, "high": 102, "low": 99, "close": 100}
_BULL = {"open": 100, "high": 105, "low": 100, "close": 105}
_BEAR = {"open": 105, "high": 105, "low": 100, "close": 100}

class _PoisonFuture(dict):
    def get(self, key, default=None):
        if key != "closed_ms":
            raise AssertionError(f"inspected {key} on future row")
        return super().get(key, default)

def _ep(ref, at, closed_ms, net, symbol, side, bar2, spread=2, low=100, high=105):
    return {"ref": ref, "at": at, "closed_ms": closed_ms, "net": net,
            "facts": {"symbol": symbol, "side": side, "low": low, "high": high,
                      "spread": spread, "bars": [dict(_DOJI), dict(_DOJI), dict(bar2)]}}

def _sample(n_ts=16, flip_holdout=False):
    rows = []
    for i in range(n_ts):
        side = "BUY" if i % 2 == 0 else "SELL"
        good, bad = (_BULL, _BEAR) if side == "BUY" else (_BEAR, _BULL)
        g_net, b_net = (-40, 40) if (flip_holdout and i >= 12) else (40, -40)
        rows.append(_ep(f"g{i}", i * 1000, i * 1000 + 500, g_net, PAIRS[i % 4], side, good))
        rows.append(_ep(f"b{i}", i * 1000, i * 1000 + 500, b_net, PAIRS[i % 4], side, bad))
    return rows

class TestOvernightDiscovery(unittest.TestCase):
    def test_known_profitable_synthetic_sample(self):
        rows, cutoff = _sample(), 30000
        res = discover(iter(rows), cutoff)
        self.assertEqual(res["status"], "ok")
        self.assertIs(res["order_authority"], False)
        self.assertIs(res["diagnostic_only"], True)
        self.assertEqual(res["selected"], "strong_oriented_impulse")
        self.assertEqual(res["frozen_at_ms"], cutoff)
        self.assertEqual(res["holdout"]["baseline"]["skip_rate"], 0.0)
        self.assertEqual(res["holdout"]["selected"]["skip_rate"], 0.5)
        self.assertEqual(res["holdout"]["selected"]["stress_net_cents"], 160 - 4 * STRESS_CENTS)
        self.assertGreater(res["holdout"]["selected"]["mean_stress_cents"], res["holdout"]["baseline"]["mean_stress_cents"])
        self.assertEqual(set(res["by_pair"]), set(PAIRS))
        for c in res["candidates"].values():
            self.assertEqual(set(c), {"eligible", "train", "val"})
        self.assertEqual(json.dumps(res, sort_keys=True, allow_nan=False),
                         json.dumps(discover(reversed(rows), cutoff), sort_keys=True, allow_nan=False))

    def test_future_perturbation_ignored_before_features(self):
        base, cutoff = _sample(), 30000
        r0 = discover(base, cutoff)
        future = [_PoisonFuture(ref="g0", at=0, closed_ms=cutoff, net=-9999, facts={}),
                  _PoisonFuture(ref="f1", at=cutoff - 10, closed_ms=cutoff + 500, net=9999, facts={})]
        r1 = discover(base + future, cutoff)
        self.assertEqual(r1["counts"]["ignored_future"], 2)
        for k in ("status", "selected", "frozen_at_ms", "candidates", "holdout", "by_pair"):
            self.assertEqual(r1[k], r0[k])

    def test_sparse_and_overlap_purging(self):
        for rows in ([], _sample(2), [_ep(f"s{i}", 1000, 1500, 10, "EURUSD", "BUY", _BULL) for i in range(20)],
                     [_ep(f"p{i}", i * 1000, 20000, 10, "EURUSD", "BUY", _BULL) for i in range(16)]):
            res = discover(rows, 30000)
            self.assertEqual(res["status"], "insufficient")
            self.assertIs(res["order_authority"], False)
            self.assertIsNone(res["selected"])
            self.assertIsNone(res["holdout"])

    def test_adverse_age_and_holdout_honesty(self):
        base, cutoff = _sample(), 16000
        r0 = discover(base, cutoff)
        adverse = [_ep("open_cross", 15900, 16000, -5000, "EURUSD", "BUY", _BULL),
                   _ep("neg_age", 10000, 9999, 5000, "EURUSD", "BUY", _BULL)]
        r1 = discover(base + adverse, cutoff)
        self.assertEqual(r1["counts"]["ignored_future"], 1)
        self.assertEqual(r1["counts"]["ignored_invalid"], 1)
        self.assertEqual(r1["holdout"], r0["holdout"])
        flipped = discover(_sample(flip_holdout=True), 30000)
        self.assertEqual(flipped["selected"], "strong_oriented_impulse")
        self.assertLess(flipped["holdout"]["selected"]["stress_net_cents"], 0)
