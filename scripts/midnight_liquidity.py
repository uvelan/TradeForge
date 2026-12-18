"""Verify raw Midnight quote archives and explain the observed touch labels."""
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
from statistics import median

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from research_backend.app.midnight_continuation import observe
from research_backend.app.midnight_history import archive_for, local_runs
from research_backend.app.midnight_market import group_minutes
from research_backend.app.midnight_liquidity import execution_label, liquidity, recent_reach
from scripts.midnight_learning import canonical, require

REACH_KEY = ("brokers-mt5", "AUDUSD")


def verified_bytes(directory, part):
    path = directory / part["file"]
    require(path.name == part["file"] and not path.is_symlink(), "Invalid tick partition path")
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == part["sha256"], "Changed tick archive")
    return raw


def read_quotes(directory, part):
    raw = verified_bytes(directory, part)
    table = pq.ParquetFile(pa.BufferReader(raw)).read(columns=["ms", "bid", "ask"])
    q = np.column_stack([col.to_numpy() for col in table.columns])
    require(len(q) == part["rows"] and len(q) and np.issubdtype(q.dtype, np.signedinteger)
            and (np.diff(q[:, 0]) >= 0).all() and (q[:, 1] > 0).all()
            and (q[:, 2] >= q[:, 1]).all(), "Invalid historical ticks")
    return q


class TickAudit:
    def __init__(self, cfg):
        self.cfg = cfg
        self.runs = {pin["id"]: pin for pin, _ in local_runs()}
        self.flow = defaultdict(dict)
        self.samples = defaultdict(list)
        self.orders = defaultdict(Counter)
        self.validation_orders = defaultdict(Counter)

    def open_feed(self, broker, run):
        pin = self.runs[run]
        self.broker = broker
        self.root = archive_for(pin)
        raw = (self.root / "manifest.json").read_bytes()
        require(sha256(raw).hexdigest() == pin["quote_manifest_sha256"], "Changed quote manifest")
        parts = json.loads(raw)["partitions"]
        self.parts = {(p["symbol"], p["day"]): p for p in parts}
        require(len(self.parts) == len(parts), "Duplicate quote partition")

    def record_flow(self, key, q, decision, side, plan):
        require(decision not in self.flow[key], "Duplicate quote feature time")
        args = q, decision, side, plan, self.cfg
        flow = liquidity(*args)
        if key == REACH_KEY:
            flow["reach"] = recent_reach(*args)
        self.flow[key][decision] = flow
        return flow

    def inspect(self, session, cases):
        symbol, day = session["symbol"], session["day"]
        key = self.broker, symbol
        for c in session["execution"]:
            if any(e["state"] == "order" for e in c["execution"]):
                reason = c["reason"] or c["state"]
                self.orders[key][reason] += 1
                if day >= "2026-01-01":
                    self.validation_orders[key][reason] += 1
        if not cases:
            return
        q = read_quotes(self.root, self.parts[symbol, day])
        for case, obs, selected in cases:
            decision = case["decision"]
            args = q, decision, case["side"], case["plan"]
            flow = self.record_flow(key, *args)
            label = execution_label(*args, self.cfg)
            require((label["reason"] == "touch") == obs["touch"], "Retest label disagreement")
            # Reconstruct coordinates and follow-through as well as first touch.
            left, right = q[:, 0].searchsorted([(decision - 540)*1000, decision*1000])
            minutes = group_minutes(q[left:right, 0], q[left:right, 1])
            replay = observe(q, minutes, date.fromisoformat(day), decision,
                             case["side"], case["plan"], self.cfg)
            require(replay is not None and canonical(dict(symbol=symbol, case=case["case"],
                    **asdict(replay))) == canonical(obs), "Observation disagrees with tick replay")
            if selected:
                self.samples[key].append(dict(day=day, **flow, **label))

    def report(self):
        def describe(samples):
            return dict(count=len(samples), first_event=dict(Counter(s["reason"] for s in samples)),
                        blocked_touches=sum(s["blocked_touch"] for s in samples),
                        bid_only=sum(s["bid_only"] for s in samples),
                        medians={k: median(s[k] for s in samples) for k in
                                 ("distance", "movement", "seconds", "changes", "gaps")} if samples else {})

        return [dict(broker=b, symbol=s, verified=len(self.flow[b, s]), orders=dict(self.orders[b, s]),
                     validation_orders=dict(self.validation_orders[b, s]),
                     development=describe([r for r in rows if r["day"] < "2026-01-01"]),
                     validation=describe([r for r in rows if r["day"] >= "2026-01-01"]))
                for (b, s), rows in sorted(self.samples.items())]
