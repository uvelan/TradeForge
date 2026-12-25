"""Audit completed Midnight captures and rebuild the isolated rejected-signal learner."""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter
from dataclasses import asdict, fields
from datetime import date, datetime, timedelta
from hashlib import sha256
import json

from research_backend.app.config import STORAGE_ROOT
from research_backend.app.midnight_calendar import pinned_calendar
from research_backend.app.midnight_continuation import Observation, estimate, observe
from research_backend.app.midnight_detector import detect, gap
from research_backend.app.midnight_forward import candidates
from research_backend.app.midnight_history import HISTORY
from research_backend.app.midnight_market import Market, NY, aggregate, session_for, stamp
from research_backend.app.midnight_neighbours import additional
from research_backend.app.midnight_normalized import NormalizedMinutes
from research_backend.app.midnight_rejection_learning import (
    eligible, learn, level_path, outcome, shadow, touch_forecasts,
)
from research_backend.app.strategy_midnight import rules_for
from scripts.midnight_learning import FEEDS, canonical, require
from scripts.midnight_liquidity import REACH_KEY, TickAudit, verified_bytes
from scripts.midnight_research_cache import AuditCache, atomic_write, revision
from scripts.midnight_monitor import SourceIndex, checked, digest, inputs, source_day, study_root


def history(root, broker, pin, rules, cache_dir, version):
    run, end = pin["run"], pin["end"]
    baseline = defaultdict(list)
    ticks = TickAudit(rules["variants"]["adaptive"])
    cache = AuditCache(cache_dir, version)
    folder = root / broker
    receipt = json.loads((folder / "receipt.json").read_bytes())
    ledger = (folder / "historical.jsonl").read_bytes()
    raw = (folder / "observations.jsonl").read_bytes()
    require(receipt["run"] == run and receipt["registration"] == digest(root / "registration.json")
            and receipt["ledger"] == sha256(ledger).hexdigest()
            and receipt["observations"] == sha256(raw).hexdigest(), "Unverified history")
    labels = {}
    for row in map(json.loads, raw.splitlines()):
        key = row["day"], row["symbol"], row["case"]
        require(key not in labels and row["day"] <= end and row["day"] != rules["reference"],
                "Duplicate or out-of-window observation")
        labels[key] = row
        baseline[broker, row["symbol"]].append(Observation(**{
            f.name: row[f.name] for f in fields(Observation)
        }))
    ticks.open_feed(broker, run)
    key = cache.key("history", broker, receipt, rules)
    snapshot = cache.get(key)
    if snapshot is not None:
        # A cache hit saves decoding and modelling, never source integrity checks.
        for symbol, day in sorted({(symbol, day) for day, symbol, _ in labels}):
            verified_bytes(ticks.root, ticks.parts[symbol, day])
        for symbol, values in snapshot["flow"].items():
            ticks.flow[broker, symbol] = {int(t): v for t, v in values.items()}
        return snapshot["rows"], baseline, ticks.flow, snapshot["report"], True

    rows = []
    for session in map(json.loads, ledger.splitlines()):
        cases = []
        for case in session["execution"]:
            obs = labels.pop((session["day"], session["symbol"], case["case"]), None)
            if obs is None:
                continue
            require(obs["decision"] == case["decision"], "Observation time mismatch")
            selected = (session["complete"] and case["state"] == "rejected"
                        and eligible(case["gates"], case["plan"], case["side"], rules["variants"]["adaptive"]))
            cases.append((case, obs, selected))
            if selected:
                rows.append(dict(obs, broker=broker))
        ticks.inspect(session, cases)
    require(not labels, "Unmatched observations")
    forecasts(rows, baseline, ticks)
    report = ticks.report()
    cache.put(key, dict(rows=rows, flow={s: v for (_, s), v in ticks.flow.items()}, report=report))
    return rows, baseline, ticks.flow, report, False


def histories(root, doc, rules, cache, workers):
    jobs = [(root, b, doc["feeds"][b], rules, cache.path.parent if cache.path else None,
             cache.version) for b in FEEDS]
    if workers == 1:
        return [history(*job) for job in jobs]
    # CPU work is independent by broker. A stable join preserves the serial order.
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(history, *job) for job in jobs]
        return [job.result() for job in jobs]


def forecasts(rows, baseline, ticks, *, forward=None):
    """Reconstruct the frozen continuation estimator as of each decision day."""
    groups = defaultdict(list)
    for row in rows:
        key = row["broker"], row["symbol"]
        groups[key].append(row)
        population = baseline[key]
        day = date.fromisoformat(row["day"])
        row["baseline"] = {
            label: estimate(population, row["coords"], day, label == "continuation")["probability"]
            for label in ("touch", "continuation")
        }
    for key, targets in groups.items():
        population = baseline[key]
        if forward is not None:
            earlier = [r for r in forward if (r["broker"], r["symbol"]) == key]
            population = population + [Observation(**{f.name: r[f.name] for f in fields(Observation)})
                                       for r in earlier + targets]
        old = touch_forecasts(population, targets)
        prior = touch_forecasts(population, targets, flow=ticks.flow[key]) if key[1] == "AUDUSD" else old
        current = (touch_forecasts(population, targets, flow=ticks.flow[key], use_reach=True)
                   if key == REACH_KEY else prior)
        for row, previous, original, prediction in zip(targets, old, prior, current, strict=True):
            row["before_liquidity"] = previous
            row["before_reach"] = original
            row["liquidity"] = prediction


def scan(symbol, day, q, m, prev, rules, cal):
    """Rebuild every possible M3 decision with future ticks and bars removed."""
    cfg = rules["variants"]["adaptive"]
    found = {}
    gaps = checks = 0
    for cut in range(stamp(day, rules["open_hour"]), stamp(day, rules["end_hour"]), 180):
        checks += 1
        bars = NormalizedMinutes({k: v for k, v in m.items() if k + 60 <= cut}, m.evidence, m.reference)
        quotes = q[:q[:, 0].searchsorted(cut * 1000, "right")]
        last = [aggregate(bars, cut - n * 180, 180) for n in (3, 2, 1)]
        if all(last) and gap(*last, 180):
            gaps += 1
        args = symbol, day, bars, quotes, prev, cfg, rules
        base, _ = detect(*args, "adaptive", cut, cal)
        control = base + additional(*args, cut, cal, base)
        extra = candidates(*args, cut, cal, control)
        for c in control + extra:
            if c["decision"] == cut:
                require(cut not in found, "Duplicate decision slot")
                found[cut] = c
    return found, checks, gaps


def audit_session(broker, day, item, market, rules, cal, rows, ticks):
    symbol = item["symbol"]
    close = stamp(day, 5)
    q, m, prev = session_for(market, day, "adaptive")
    require(len(q) and q[0, 0] <= stamp(day)*1000 + 60000 and q[-1, 0] >= (close+60)*1000
            and (q[:, 1] > 0).all() and (q[:, 2] >= q[:, 1]).all()
            and (q[1:, 0] >= q[:-1, 0]).all(), "Invalid capture")
    complete = all(t in m for t in range(stamp(day), close, 60))
    require(complete == item["complete"], "Session completeness mismatch")
    found, checks, gaps = scan(symbol, day, q, m, prev, rules, cal)
    stored = {c["decision"]: c for c in item["forward"]}
    controls = {c["case"]: c for c in item["execution"]}
    require(len(controls) == len(item["execution"]) and len(stored) == len(item["forward"])
            and controls.keys() <= {c["case"] for c in stored.values()}
            and stored.keys() <= found.keys(), "Missing decision on prefix replay")
    report = dict(broker=broker, symbol=symbol, day=str(day), checks=checks, gaps=gaps,
                  complete=item["complete"], previous=prev is not None, cases=[], unrecorded=[])
    for cut, c in found.items():
        event = c["events"][-1]
        if cut not in stored:
            report["unrecorded"].append(dict(decision=cut, state=event["state"], reason=event.get("reason")))
            continue
        saved = stored[cut]
        require(saved["case"] == c["id"] and saved["plan"] == c["plan"] and saved["side"] == c["branch"]
                and c["gates"].items() <= saved["gates"].items()
                and (event["state"] == "qualified" or saved["reason"] == event["reason"]),
                "Replay disagrees with recorded decision")
        record = controls.get(c["id"], saved)
        require(all(record[k] == saved[k] for k in ("decision", "side", "plan", "pattern"))
                and c["gates"].items() <= record["gates"].items()
                and (event["state"] == "qualified" or
                     (record["state"] == "rejected" and record["reason"] == event["reason"])),
                "Repriced or reactivated control")
        entry = dict(case=c["id"], decision=cut, side=c["branch"], pattern=c["pattern"],
                     gates=record["gates"], plan=c["plan"], state=record["state"],
                     qualified=event["state"] == "qualified", reason=record["reason"],
                     volume=c.get("volume"), bias=c.get("hypothesis", {}).get("bias"),
                     external_levels=c.get("external_levels"), impulse=c.get("impulse"))
        report["cases"].append(entry)
        if record["state"] != "rejected" or not item["complete"]:
            continue
        entry["levels"] = level_path(q, c["branch"], c["plan"], cut*1000 + rules["latency_ms"], close*1000)
        entry["simulation"] = None
        entry["outcome"] = "NOT_SIMULATED"
        if (c["id"] not in controls or event["state"] != "rejected"
                or not eligible(record["gates"], record["plan"], record["side"], rules["variants"]["adaptive"])):
            continue
        trial = shadow(c, q, m, close, rules, cal)
        entry["simulation"] = trial
        entry["outcome"] = outcome(trial, entry["levels"])
        if trial is not None and str(day) != rules["reference"]:
            obs = observe(q, m, day, cut, c["branch"], c["plan"], rules["variants"]["adaptive"])
            if obs is not None:
                ticks.record_flow((broker, symbol), q, cut, c["branch"], c["plan"])
                rows.append(dict(broker=broker, symbol=symbol, case=c["id"], **asdict(obs)))
                entry["observation"] = len(rows) - 1
    return report


def compare_reach(rows):
    """Compute the previous model on exactly the same as-of observations."""
    prior, before = learn([dict(r, liquidity=r["before_reach"]) for r in rows])
    guarded = [dict(row, touch_ceiling=result["touch"]["probability"])
               if (row["broker"], row["symbol"]) == REACH_KEY else row
               for row, result in zip(rows, prior, strict=True)]
    current, metrics = learn(guarded)
    return prior, before, current, metrics


def historical_report(rows, ticks):
    _, previous = learn([dict(r, liquidity=r["before_liquidity"]) for r in rows])
    prior_scores, before_reach, current_scores, metrics = compare_reach(rows)
    comparisons = []
    for row, prior, current in zip(rows, prior_scores, current_scores, strict=True):
        if (row["broker"], row["symbol"]) != REACH_KEY or prior["touch"]["probability"] is None:
            continue
        flow = ticks.flow[REACH_KEY][row["decision"]]
        comparisons.append(dict(day=row["day"], case=row["case"], decision=row["decision"],
                                gaps=flow["gaps"], reach=flow["reach"], touch=row["touch"],
                                unrestricted=current["touch"]["unrestricted"], capped=current["touch"]["capped"],
                                before=prior["touch"]["probability"], after=current["touch"]["probability"]))
    return dict(before_liquidity=previous, before_reach=before_reach, metrics=metrics, mt5_audusd=comparisons)


def forward_day(broker, day, receipt, manifest, archive, cal, rules, ticks, population, past, earlier):
    """Only new sessions are scanned. Restore previous observations for causal estimates."""
    fresh, sessions = [], []
    for item in receipt["sessions"]:
        symbol = item["symbol"]
        evidence = {f"{symbol}/{day}": dict(status="ticks_only", extra=[])}
        market = Market(manifest.parent, archive, symbol, rollover=True, verified_minutes=evidence)
        require(len(market.parts) == sum(p["symbol"] == symbol for p in archive["partitions"]),
                "Duplicate partition")
        sessions.append(audit_session(broker, day, item, market, rules, cal, fresh, ticks))
    if fresh:
        forecasts(fresh, population, ticks, forward=earlier)
        _, _, results, _ = compare_reach(past + fresh)
        for session in sessions:
            for case in session["cases"]:
                if "observation" in case:
                    i = case.pop("observation")
                    case.update(forecast=results[len(past)+i], touch=fresh[i]["touch"],
                                continuation=fresh[i]["continuation"])
    return dict(sessions=sessions, rows=fresh,
                flow=[ticks.flow[broker, r["symbol"]][r["decision"]] for r in fresh])


def audit(through, *, workers=1, cache_dir=None, stats=None):
    require(1 <= workers <= len(FEEDS), "Invalid worker count")
    roots = inputs()
    doc = checked(study_root(), roots)
    rules = rules_for("adaptive")
    registration = digest(study_root() / "registration.json")
    cache = AuditCache(cache_dir, revision(registration))
    first = date.fromisoformat(doc["first_session"])
    require(first <= through and stamp(through, 5) + 60 <= datetime.now(NY).timestamp(),
            "Outside completed forward window")
    index = SourceIndex()
    rows, sessions, missing = [], [], []
    baseline = defaultdict(list)
    ticks = TickAudit(rules["variants"]["adaptive"])
    tick_report = []
    for data, population, flow, summary, hit in histories(roots[1], doc, rules, cache, workers):
        rows.extend(data)
        baseline.update(population)
        ticks.flow.update(flow)
        tick_report.extend(summary)
        cache.hits += int(hit)
        cache.misses += int(not hit)
    historical_count = len(rows)
    tick_report.sort(key=lambda item: (item["broker"], item["symbol"]))
    history_key = cache.key("scores", rows)
    scores = cache.get(history_key)
    if scores is None:
        scores = historical_report(rows, ticks)
        cache.put(history_key, scores)
    for broker in FEEDS:
        chain = cache.key("forward", history_key, broker)
        past = [r for r in rows[:historical_count] if r["broker"] == broker]
        earlier = []
        for offset in range((through - first).days + 1):
            day = first + timedelta(days=offset)
            if day.weekday() >= 5:
                continue
            verified = source_day(doc, roots, broker, day, index, True)
            if verified is None:
                missing.append(dict(broker=broker, day=str(day)))
                continue
            raw = (roots[0] / "prospective" / broker / f"{day}.json").read_bytes()
            require(sha256(raw).hexdigest() == verified[0][0], "Changed receipt")
            receipt = json.loads(raw)
            manifest, archive = index.manifest(roots[0] / "captures" / broker, receipt["quotes"])
            cal = pinned_calendar(HISTORY / broker, receipt["calendar"])
            require(archive["basis"] == "bid/ask integer 1e-5", "Price basis mismatch")
            # Warmup quotes feed prior-day and volume checks. Recheck on hits too.
            for part in archive["partitions"]:
                if "error" not in part and part["day"] != str(day):
                    verified_bytes(manifest.parent, part)
            chain = cache.key(chain, str(day), verified[0])
            snapshot = cache.get(chain)
            if snapshot is None:
                snapshot = forward_day(broker, day, receipt, manifest, archive, cal, rules, ticks,
                                       baseline, past, earlier)
                cache.put(chain, snapshot)
            for row, flow in zip(snapshot["rows"], snapshot["flow"], strict=True):
                ticks.flow[broker, row["symbol"]][row["decision"]] = flow
                earlier.append(row)
                past.append(row)
                rows.append(row)
            sessions.extend(dict(s, receipts=verified[0]) for s in snapshot["sessions"])
    require(digest(study_root() / "registration.json") == registration and
            checked(study_root(), roots) == doc and revision(registration) == cache.version,
            "Study or audit changed while replaying")
    if stats is not None:
        stats.update(workers=workers, hits=cache.hits, misses=cache.misses)
    return dict(through=str(through), sessions=sessions, unavailable=missing, tick_audit=tick_report,
                **scores,
                observations=len(rows), historical=historical_count,
                registration=registration)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--cache-dir", type=Path, help="Disposable local research database, preferably on SSD")
    parser.add_argument("--workers", type=int, choices=range(1, len(FEEDS)+1), default=1)
    args = parser.parse_args()
    stats = {}
    started = perf_counter()
    report = audit(args.through, workers=args.workers, cache_dir=args.cache_dir, stats=stats)
    folder = STORAGE_ROOT / "runtime/midnight-rejection-audit"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (report["through"] + ".reach.json")
    atomic_write(path, report)
    print(path, report["observations"], "observations", digest(path), stats, round(perf_counter()-started, 3), "s")
