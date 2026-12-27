"""Local, veto-only reviewers for the FX diagnostic paper books."""
from concurrent.futures import Future
from queue import Full, Queue, ShutDown
from threading import Thread
import json
import math
import time

import httpx

from scripts import ai_forward as forward, ai_live_paper as live

LOCAL = "http://127.0.0.1:11434"
MODELS = {"gemma": "gemma3:4b", "bonsai": "bonsai-2:27b"}
REASONS = ("ALIGNED", "WEAK_IMPULSE", "CONFLICT", "COST", "INVALIDATION", "UNCERTAIN")
SCHEMA = dict(type="object", additionalProperties=False, required=["verdict", "reason"],
              properties=dict(verdict=dict(type="string", enum=["PASS", "SKIP"]),
                              reason=dict(type="string", enum=list(REASONS))))


def _chat(client, name, prompt, facts, schema):
    body = dict(model=MODELS[name], stream=False, think=False, format=schema, keep_alive="5m",
                options=dict(temperature=0, seed=42, num_ctx=2048, num_predict=64),
                messages=[dict(role="user", content=prompt+"\n"+json.dumps(facts, allow_nan=False))])
    response = client.post("/api/chat", json=body).raise_for_status().json()
    if (response.get("model") != MODELS[name] or response.get("done_reason") != "stop"
            or response.get("done") is not True):
        raise ValueError("Incomplete local review")
    return json.loads(response["message"]["content"])


def direction(facts):
    sign = {"BUY":1, "SELL":-1}[facts["side"]]
    _, middle, last = facts["bars"]
    return dict(side=facts["side"], ticker=facts["symbol"],
                direction_adjusted_15m=sign*facts["move_15m"],
                direction_adjusted_60m=sign*facts["move_60m"],
                gap_size=facts["high"]-facts["low"], spread=facts["spread"],
                impulse=sign*(middle["close"]-middle["open"]),
                follow_through=sign*(last["close"]-last["open"]))


def _gemma(client, facts):
    evidence = direction(facts)
    moves = [evidence["direction_adjusted_15m"], evidence["direction_adjusted_60m"]]
    allowed = ["WEAK_IMPULSE", "UNCERTAIN"]
    if min(moves) < 0:
        allowed.append("CONFLICT")
    elif min(moves) > 0 and evidence["impulse"] > 0:
        allowed.insert(0, "ALIGNED")
    schema = dict(type="object", required=["assessment"], additionalProperties=False,
                  properties=dict(assessment=dict(type="string", enum=allowed)))
    prompt = ("Review an M1 fair value gap for a paper simulation. All moves in points have already "
              "been oriented to the proposed trade. Positive means supportive for BOTH buy and sell. "
              "Negative is opposing. Choose one label for direction and candle quality only. "
              "CONFLICT requires a negative 15m or 60m value. WEAK_IMPULSE means an unconvincing "
              "impulse or reversal. ALIGNED means both moves support a credible impulse. "
              "UNCERTAIN means insufficient evidence. A separate engine enforces retest and risk.")
    result = _chat(client, "gemma", prompt, evidence, schema)
    if (not isinstance(result, dict) or set(result) != {"assessment"}
            or result["assessment"] not in allowed):
        raise ValueError("Unsupported Gemma assessment")
    reason = result["assessment"]
    detail = (f"{facts['side']} · direction-adjusted points (positive supports trade): "
              f"15m {moves[0]:+d}, 60m {moves[1]:+d}, impulse {evidence['impulse']:+d}, "
              f"follow-through {evidence['follow_through']:+d}.")
    return dict(reason=reason, verdict="PASS" if reason == "ALIGNED" else "SKIP",
                detail=detail, evidence=evidence, policy="direction-v2")


def review(client, name, facts):
    if name == "gemma":
        return _gemma(client, facts)
    prompt = ("Review this simulated M1 bid-chart gap setup before a possible retest. "
              "Prices and changes are integer points. A separate engine requires a fresh retest. "
              "Do not forecast a fill or invent evidence. Stress-test the proposed direction, spread, "
              "invalidation risk and room for the target. Reply in JSON. PASS only with ALIGNED. "
              "Otherwise SKIP with WEAK_IMPULSE, CONFLICT, COST, INVALIDATION or UNCERTAIN.")
    row = _chat(client, name, prompt, facts, SCHEMA)
    if (not isinstance(row, dict) or set(row) != {"verdict", "reason"}
            or row["verdict"] not in ("PASS", "SKIP") or row["reason"] not in REASONS
            or (row["verdict"] == "PASS") != (row["reason"] == "ALIGNED")):
        raise ValueError("Invalid local review")
    if facts:
        e = direction(facts)
        row["detail"] = (f"{facts['side']} · gap {e['gap_size']} points, spread {e['spread']}, "
                         f"stop {facts['stop_points']}, target {facts['target_points']}. "
                         f"Signed price moves: 15m {facts['move_15m']:+d}, 60m {facts['move_60m']:+d}. "
                         f"Directional impulse {e['impulse']:+d}, follow-through {e['follow_through']:+d}.")
    return row


def moves(mt, facts):
    """Read the primary only. Neither standalone LLM depends on the FX model or its peers."""
    close = facts["close_ms"]
    ms, bid, _ = live.ticks(mt, facts["symbol"], close-61*60000, close)
    if not len(ms) or int(bid[-1]) != facts["bars"][-1]["close"]:
        raise ValueError("Missing or changed primary close")
    values = {}
    for minutes in (15, 60):
        end = close-minutes*60000
        i = int(ms.searchsorted(end))-1
        if i < 0 or ms[i] < end-60000 or ms[-1] < close-60000:
            raise ValueError("Incomplete trend context")
        values[f"move_{minutes}m"] = int(bid[-1]-bid[i])
    return dict(changes=values)


def history(mt, close):
    """Only completed demo minutes before the pinned signal."""
    result = {}
    for symbol in forward.GROUPS["Forex"]:
        ms, bid, ask = live.ticks(mt, symbol, close-360*60000, close)
        if not len(ms):
            raise ValueError("Missing history")
        table = live.candles(ms, bid, ask, feed=live.FEED)
        minutes = table["time"].to_numpy().astype("datetime64[m]").astype("int64")
        result[symbol] = minutes, {k: table[k].to_numpy() for k in live.ft.FIELDS}
    return result


def score(model, prefix, facts):
    """Run the trained v6 heads on the matching M15/M1 FVG family only.

    This is a diagnostic raw-score filter, separate from the calibrated v6
    portfolio's ranking across families and its own exit policy.
    """
    import numpy as np
    symbols = forward.GROUPS["Forex"]
    name, minute = facts["symbol"], facts["close_ms"] // 60000
    t, d = prefix[name]
    if (len(t) < 241 or list(t[-3:]) != list(range(minute-3, minute))
            or any(int(d["bid_"+k][i-3]) != price for i, bar in enumerate(facts["bars"])
                   for k, price in bar.items())):
        raise ValueError("Mismatched candle history")
    t = np.append(t, minute)
    d = {k: np.append(v, 1 if k == "ticks" else facts[k.split("_")[0]]) for k, v in d.items()}
    trace = {}
    rows = forward.op.opportunities(name, symbols.index(name), 0, t, d,
        *prefix[forward.op.PEERS[name]], forward.Costs(), 0, balanced=True,
        decision_minute=minute, trace=trace)
    meta = model["meta"]
    cutoff = float(meta["holdout"]["cutoff"])
    if rows is None or rows.empty:
        from scripts.ai_execution import CUTOFF, HOLD, charges
        atr = np.mean((d["bid_high"]-d["bid_low"])[-15:-1])
        remaining = max(0, min(HOLD[1], CUTOFF-minute%1440))
        raw_risk = float(forward.op.horizon_distance(name, atr, 1, remaining))
        slip, fee = charges(name, (facts["bid"]+facts["ask"])/2, forward.Costs())
        cost = facts["spread"]+2*slip+fee
        reason = trace.get("filter", "NO_FEATURES")
        why = {"TRIGGER_HISTORY":"Missing trigger or parent history", "NO_PATTERN":"No matching pattern",
               "MISSING_TRIGGER":"Missing decision bar", "NO_VOLATILITY":"Insufficient volatility",
               "SESSION_LIMIT":"Less than half the holding window left", "COST_LIMIT":"Excess cost"}
        risk = int(raw_risk) if math.isfinite(raw_risk) and raw_risk > 0 else 0
        if not math.isfinite(cost):
            cost_detail = (f"Unavailable cost / {risk} model risk points (limit 15%)."
                           if reason != "NO_VOLATILITY" and risk > 0
                           else "Unavailable cost / unavailable model risk (limit 15%).")
        elif reason == "NO_VOLATILITY" or risk <= 0:
            cost_detail = f"Cost {cost:g} points / unavailable model risk (limit 15%)."
        else:
            cost_detail = (f"Cost {cost:g} points / {risk} model risk points "
                           f"= {cost/risk:.2%} (limit 15%).")
        return dict(verdict="SKIP", reason=reason, cutoff=cutoff,
                    detail=f"{why.get(reason,'No usable features')}. {cost_detail} Spread {facts['spread']} points.")
    rows = rows[(rows.strategy == forward.op.FAMILIES.index("FVG")) &
                (rows.buy == (facts["side"] == "BUY"))].copy().reset_index(drop=True)
    if len(rows) != 1:
        return dict(verdict="SKIP", reason="NO_MATCHING_FVG", cutoff=cutoff,
                    detail=f"Expected one matching {facts['side']} M15/M1 FVG, found {len(rows)}.")
    forward.risk.context(rows, t, d)
    forward.entry.relative_moves(rows, symbols, prefix.__getitem__)
    missing = int(rows.isna().sum().sum())
    if missing or not forward.risk.admissible(rows).all():
        r = rows.iloc[0]
        return dict(verdict="SKIP", reason="RISK_FILTER", cutoff=cutoff, missing_features=missing,
                    detail=f"Missing features {missing}, cost {r.cost_r:.2%} "
                           f"(max 15%), spread ratio {r.spread_ratio:.2f} (max 1.75), "
                           f"coverage {r.coverage60:.1%} (min 95%), remaining {r.remaining:.1%} (min 50%).")
    forward.project(rows, meta["regimes"])
    prediction = forward.selector.predictions(*model["heads"], rows, stable=True, entry=meta["entry"])
    value = float(prediction.score.iloc[0])
    if not all(map(math.isfinite, (value, cutoff))):
        raise ValueError("Nonfinite model output")
    return dict(score=value, cutoff=cutoff, verdict="PASS" if value >= cutoff else "SKIP",
                detail=f"Forex v6 score {value:+.5f}R vs cutoff {cutoff:+.5f}R, "
                       f"margin {value-cutoff:+.5f}R. Cost {rows.iloc[0].cost_r:.2%} of model risk.",
                reason="ABOVE_CUTOFF" if value >= cutoff else "BELOW_CUTOFF")


def measured(call, *args):
    started = time.monotonic()
    try:
        row = call(*args)
    except Exception as error:
        why = (str(error) if type(error) is ValueError and str(error) in {
            "Mismatched candle history", "Missing or changed primary close", "Missing history",
            "Incomplete trend context", "Unsupported Gemma assessment", "Incomplete local review",
            "Invalid local review", "Nonfinite model output", "Invalid tick order or prices"}
            else type(error).__name__)
        row = dict(verdict="SKIP", reason="UNAVAILABLE", error=type(error).__name__,
                   detail=f"{why} during {call.__name__}. No verified approval.")
        print("Reviewer unavailable:", type(error).__name__, str(error)[:160], flush=True)
    return dict(row, finished_ms=live.clock(), latency_ms=round(1000*(time.monotonic()-started)))


class _ReviewQueue:
    """One read-only worker. A stalled provider must never hold up the paper owner."""
    def __init__(self, close):
        # One minute of context + score (or two chat votes) per pair.
        self.queue = Queue(maxsize=2 * len(forward.GROUPS["Forex"]))
        self.thread = Thread(target=self._run, args=(close,), daemon=True)
        self.thread.start()

    def _run(self, close):
        try:
            while True:
                try:
                    job, call, args = self.queue.get()
                except ShutDown:
                    return
                if job.set_running_or_notify_cancel():
                    try:
                        job.set_result(call(*args))
                    except Exception as exc:
                        job.set_exception(exc)
        finally:
            # Never close the client/terminal underneath an active read.
            close()

    def submit(self, call, *args):
        job = Future()
        try:
            self.queue.put_nowait((job, call, args))
        except Full:
            return None
        return job

    def stop(self):
        self.queue.shutdown()
        while not self.queue.empty():
            try:
                job, _, _ = self.queue.get_nowait()
            except ShutDown:
                break
            job.cancel()


class Reviewers:
    """No model work runs on the thread protecting positions."""
    def __init__(self, mt, model):
        self.mt, self.model = mt, model
        self.client = httpx.Client(base_url=LOCAL, trust_env=False, timeout=55)
        try:
            self.local = _ReviewQueue(lambda: self.client.close())
        except BaseException:
            self.client.close()
            raise
        try:
            self.compute = _ReviewQueue(lambda: self.mt.shutdown() if self.mt is not None else None)
        except BaseException:
            self.local.stop()
            self.local.thread.join(1)
            raise
        self.jobs = {}
        self.prefix = None
        self.close = None

    def _evaluate(self, facts):
        close = facts["close_ms"]
        if close != self.close:
            self.prefix = history(self.mt, close)
            self.close = close
        return score(self.model, self.prefix, facts)

    def _llm(self, facts, name):
        if live.clock() >= facts["close_ms"]+60000:
            return dict(verdict="SKIP", reason="EXPIRED", detail="The M1 window elapsed in the local queue.")
        return review(self.client, name, facts)

    def poll(self, records):
        for key, job in list(self.jobs.items()):
            ref, name = key
            if ref not in records:
                job.cancel()
                del self.jobs[key]
                continue
            if job.done():
                vote = job.result()
                if vote["finished_ms"] >= records[ref]["facts"]["close_ms"]+60000:
                    vote = dict(verdict="SKIP",reason="EXPIRED",late=vote,finished_ms=vote["finished_ms"],
                                latency_ms=vote["latency_ms"],detail="Review finished after the M1 deadline.")
                records[ref][name] = vote
                del self.jobs[key]
            elif live.clock() >= records[ref]["facts"]["close_ms"]+60000:
                # Running calls cannot be cancelled. Discard their future and
                # let the deadline path below publish the final veto.
                job.cancel()
                del self.jobs[key]
        # Review even vetoed opportunities for comparison, without ever
        # letting a language model reverse a negative model decision.
        for name in ("context", "ml", *MODELS):
            for ref, row in records.items():
                facts = row["facts"]
                key = (ref, name)
                if name in row or key in self.jobs:
                    continue
                if live.clock() >= facts["close_ms"]+60000:
                    row[name] = dict(verdict="SKIP", reason="EXPIRED", finished_ms=live.clock(),
                                     latency_ms=0, detail="No review completed in the M1 window.")
                    continue
                elif name == "context":
                    job = self.compute.submit(measured, moves, self.mt, facts)
                elif name == "ml":
                    job = self.compute.submit(measured, self._evaluate, facts)
                elif "context" in row:
                    if "changes" not in row["context"]:
                        row[name] = dict(row["context"], verdict="SKIP", reason="MISSING_CONTEXT")
                        continue
                    snapshot = dict(facts, **row["context"]["changes"])
                    job = self.local.submit(measured, self._llm, snapshot, name)
                else:
                    continue
                if job is None:
                    row[name] = dict(verdict="SKIP", reason="UNAVAILABLE", error="QUEUE_FULL",
                                     finished_ms=live.clock(), latency_ms=0)
                else:
                    self.jobs[key] = job

    def shutdown(self):
        deadline = time.monotonic() + 1
        for job in self.jobs.values():
            job.cancel()
        self.jobs.clear()
        for pool in (self.compute, self.local):
            pool.stop()
        for pool in (self.compute, self.local):
            pool.thread.join(max(0, deadline - time.monotonic()))
            if pool.thread.is_alive():
                print("Reviewer still busy at shutdown. Outstanding vote discarded.", flush=True)
