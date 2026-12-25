"""Pinned final walk-forward models. No portfolio, execution or broker permissions."""
import asyncio
from collections import Counter
from datetime import datetime, time
import hashlib
import json
from urllib.parse import quote

import lightgbm as lgb
import numpy as np

from research_backend.app.markets import sources
from research_backend.app.markets.contracts import IST
from scripts.india_context import CONTEXT, context_features
from scripts.india_features import FEATURES, examples
from scripts.india_indices import BROAD, MAPPING, NAMES, Index
from scripts.india_train import regular_sessions
from scripts.india_upstox import LISTINGS
from scripts.india_walk import MODELS, QUANTILES

VENUES = ("NSE", "BSE")
MINUTE = 60_000


def opening(day):
    return int(datetime.combine(day, time(9, 15), IST).timestamp()) * 1000


def assets(venue):
    return [sources.Stock(venue=venue, symbol=s, isin=i) for s, i in LISTINGS.items()]


class Candidate:
    def __init__(self, root, venue):
        if venue not in VENUES:
            raise ValueError("Unknown exchange")
        folder = root / venue
        report = json.loads((folder / "report.json").read_bytes())
        last = report["final_audit"]
        fold = last["fold"]
        if (report["venue"] != venue or report["provider"] != "UPSTOX"
                or report["diagnostic_only"] is not True or report["order_authority"] is not False
                or report["promoted"] is not False or report["broad"] != BROAD or report["mappings"] != MAPPING
                or report["features"] != list(FEATURES + CONTEXT)
                or datetime.strptime(fold, "%Y-%m-%d").date().isoformat() != fold
                or not last["train_end"] < last["valid_start"] <= last["valid_end"] < fold <= last["test_end"]):
            raise ValueError("Incompatible research manifest")
        raw = (folder / (fold + ".txt")).read_bytes()
        self.sha = hashlib.sha256(raw).hexdigest()
        if self.sha != last["model_sha256"]:
            raise ValueError("Model checksum mismatch")
        self.model = lgb.Booster(model_str=raw.decode("utf8"))
        self.venue, self.through = venue, last["test_end"]
        self.threshold, self.name = last["candidate"]["threshold"], last["config_id"]
        # Both classifier and smooth train binary objectives. Derive units from the
        # recorded training grid, never from a partial name or the sign of a cutoff.
        family, _, quantile = self.name.rpartition("-")
        objectives = {row[0]: row[1] for row in MODELS}
        objective = objectives.get(family)
        if (objective not in ("binary", "regression") or family == "reference"
                or report["model_grid"] != [list(row) for row in MODELS]
                or float(quantile) not in QUANTILES or float(quantile) not in report["validation_quantiles"]
                or (objective == "binary" and not 0 <= self.threshold <= 1)):
            raise ValueError("Invalid candidate configuration")
        self.unit = "probability" if objective == "binary" else "bps"
        if (self.model.feature_name() != report["features"] or not np.isfinite(self.threshold)
                or self.model.dump_model()["objective"].split()[0] != objective
                or self.model.current_iteration() != last["candidate"]["rounds"]):
            raise ValueError("Incompatible model")
        self.info = dict(id=self.name, sha256=self.sha, threshold=self.threshold, unit=self.unit,
                         audit_end=self.through, audit_bps=last["candidate"]["mean_net_bps"])

    def score(self, symbol, bars, indices, end):
        # Never pass the unfinished minute or future outcomes to live feature extraction.
        history = bars.copy()
        history[end + 1:] = 0
        x, _, idx = examples(history)
        ctx = context_features(history, idx, indices[MAPPING[symbol]], indices[BROAD])
        valid = np.isfinite(ctx).all(axis=1)
        if not valid.any():
            return {}
        design = np.column_stack([x, ctx])[valid]
        if not np.isfinite(design).all():
            raise ValueError("Invalid inputs")
        scores = self.model.predict(design, num_threads=1)
        if not np.isfinite(scores).all():
            raise ValueError("Invalid predictions")
        return {int(i): float(p) for i, p in zip(idx[valid], scores)}


async def intraday(key):
    return (await sources.fetch("/v3/historical-candle/intraday/" + quote(key, safe="") + "/minutes/1"))["candles"]


def index_series(rows, day, end):
    values = np.full(360, np.nan)
    for row in rows:
        ts = datetime.fromisoformat(row[0])
        if not ts.tzinfo or ts.second or ts.microsecond or ts.astimezone(IST).date() != day:
            raise ValueError("Index date mismatch")
        i = (int(ts.timestamp()) * 1000 - opening(day)) // MINUTE
        if 0 <= i <= end:
            price = float(row[4])
            if not np.isnan(values[i]) or not np.isfinite(price) or not 0 < float(row[3]) <= price <= float(row[2]):
                raise ValueError("Invalid index minute")
            values[i] = price
    return values


async def load_inputs(day, end, venues):
    if not 30 <= end < 360:
        raise ValueError("Outside model window")
    instruments = [Index(name) for name in NAMES] + [a for v in venues for a in assets(v)]
    rows = {}
    for i in range(0, len(instruments), 3):
        batch = instruments[i:i+3]
        items = await asyncio.gather(*(intraday(a.key) for a in batch), return_exceptions=True)
        rows.update((a.key, data) for a, data in zip(batch, items) if isinstance(data, list))
        await asyncio.sleep(.35)
    indices = {}
    for name in NAMES:
        try:
            indices[name] = index_series(rows[Index(name).key], day, end)
        except (KeyError, ValueError, TypeError, IndexError):
            indices[name] = np.full(360, np.nan)
    blocks = {}
    for venue in venues:
        for asset in assets(venue):
            if asset.key not in rows:
                continue
            try:
                stop = opening(day) + (end + 1) * MINUTE
                candles = [r for r in rows[asset.key] if datetime.fromisoformat(r[0]).tzinfo
                           and datetime.fromisoformat(r[0]).timestamp()*1000 < stop]
                packet = {"data": dict(start=str(day), end=str(day), symbol=asset.symbol, candles=candles)}
                sessions = regular_sessions(packet, venue, Counter(), {day: True}, quarantine=[])
                for _, bars in sessions:
                    blocks[venue, asset.symbol] = bars
            except (ValueError, TypeError, IndexError, sources.HTTPException):
                continue
    return indices, blocks
