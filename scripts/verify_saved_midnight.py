"""Run saved Midnight versions via HTTP and compare every frozen field at native precision."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, urlsplit

from scripts.midnight_backtest import population
from scripts.verify_midnight_operator import server


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/midnight-fvg/v2"
API = "/research/api/strategies/v1"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return sha256(canonical(obj).encode()).hexdigest()


def write_json(path, obj):
    path.write_bytes((json.dumps(obj, indent=2, sort_keys=True) + "\n").encode())


def read_lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def frozen(reference, mode):
    directory = reference / mode
    receipt = json.loads((DOCS / mode / "receipt.json").read_bytes())
    assert (directory / "receipt.json").read_bytes() == (DOCS / mode / "receipt.json").read_bytes()
    for file, expected in receipt["outputs"].items():
        assert sha256((directory / file).read_bytes()).hexdigest() == expected, file
    return receipt, read_lines(directory / "sessions.jsonl"), read_lines(directory / "candidates.jsonl")


def compare(observed, reference, key):
    missing = set(reference) - set(observed)
    assert not missing, (key, "missing fields", sorted(missing))
    fields = {k: observed[k] for k in reference}
    # Canonical JSON distinguishes integer prices from float prices and preserves all float digits.
    if canonical(fields) != canonical(reference):
        raise AssertionError((key, [k for k in reference if canonical(fields[k]) != canonical(reference[k])]))
    return digest(fields)


def business_counts(storage):
    with sqlite3.connect((storage / "research/tradeforge.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        return {table: db.execute(f"select count(*) from {table}").fetchone()[0]
                for table in ("trades", "journal_entries", "plan_paper_events", "midnight_operator_decisions")}


def checked(response):
    if response.is_error:
        raise RuntimeError(f"{response.status_code} {response.request.url}: {response.text[:1400]}")
    return response.json()


def verify(cli, definition, mode, reference, rules, out):
    variant = definition["definition"]["variant"]
    receipt, sessions, candidates = frozen(reference, mode)
    by_case = {c["id"]: c for c in candidates if c["variant"] == variant}
    assert len(by_case) == sum(c["variant"] == variant for c in candidates)
    by_day = {(s["symbol"], s["day"]): s for s in sessions if s["variant"] == variant}
    seen = set()
    rows = []
    runs = []
    totals = Counter()
    groups = defaultdict(Counter)
    holdout = []
    endpoint = f"{API}/{definition['strategy_id']}/midnight-runs"
    for symbol in rules["pairs"]:
        for day, split in population(rules):
            req = dict(symbol=symbol, day=str(day), version=definition["version"])
            result = checked(cli.post(endpoint, json=req))
            run_id = result["run_id"]
            summary = result["summary"]
            assert result["authority"] == "HISTORICAL_SIMULATION"
            assert result["version_id"] == definition["version_id"]
            session_hash = compare(summary, by_day[symbol, str(day)], (symbol, day))
            runs.append([symbol, str(day), run_id, session_hash])
            for case in result["cases"]:
                cid = case["id"]
                assert cid not in seen and cid in by_case, (mode, variant, cid, "duplicate or extra")
                seen.add(cid)
                frozen_case = by_case[cid]
                terminal = next((e["at"] for e in frozen_case["events"]
                                 if e["state"] in ("rejected", "ambiguous", "invalidated", "expired", "unresolved", "unfilled")), None)
                inspect_at = frozen_case.get("decision") or terminal or frozen_case["arm"]
                query = parse_qs(urlsplit(case["strategy_replay"]).query)
                assert case["inspect_at"] == inspect_at and query["at"] == [str(inspect_at)]
                assert query["case"] == [cid] and query["strategy_run"] == [run_id]
                assert query["run"] == [receipt["run"]["id"]] and query["strategy"] == [definition["strategy_id"]]
                assert query["version"] == [str(definition["version"])]
                assert case["strategy_run_id"] == run_id
                assert by_case[cid]["session"] == f"{symbol}/{day}/{variant}"
                case_hash = compare(case, by_case[cid], cid)
                rows.append([run_id, cid, case_hash])
                events = Counter(e["state"] for e in case["events"])
                group = groups[f"{symbol}/{case['branch']}/{split}"]
                for agg in (group, totals):
                    agg.update(events)
                    agg["candidates"] += 1
                    agg["structural_plans"] += int(bool(case.get("plan")))
                    if "gates" in case:
                        agg["calendar_" + case["gates"]["calendar"]] += 1
                if split == "holdout":
                    holdout.extend((e["ms"], cid, e["net_R"]) for e in case["events"] if e["state"] == "closed")
    assert seen == set(by_case) and len(runs) == len(by_day) == 522
    if variant == "strict":
        assert totals["candidates"] == 1895 and totals["order"] == totals["filled"] == totals["closed"] == 0
        if mode == "approved":
            assert [totals[k] for k in ("calendar_PASS", "calendar_NEWS_BLACKOUT", "calendar_UNKNOWN_CALENDAR",
                                        "armed", "structural_plans")] == [957, 36, 902, 22, 1]
        else:
            assert totals["calendar_UNKNOWN_CALENDAR"] == 1895
    else:
        assert (totals["order"], totals["closed"]) == (110, 93)
        returns = [r for _, _, r in sorted(holdout)]
        assert (len(returns), sum(r > 0 for r in returns), sum(r < 0 for r in returns)) == (28, 10, 18)
        assert round(sum(returns), 9) == -1.034739587
    name = f"{variant}-{mode}"
    for suffix, records in (("sessions", runs), ("cases", rows)):
        (out / f"{name}-{suffix}.jsonl").write_bytes("".join(canonical(r) + "\n" for r in records).encode())
    return dict(strategy_id=definition["strategy_id"], version=definition["version"], version_id=definition["version_id"],
                configuration_fingerprint=definition["configuration_fingerprint"], frozen_receipt=receipt,
                totals=dict(totals), by_pair_branch_split=dict(groups), sessions=len(runs), cases=len(seen),
                duplicate_cases=0, missing_cases=0, extra_cases=0, mismatched_cases=0,
                holdout_net_R=sum(x[2] for x in sorted(holdout)) if holdout else None)


def main():
    parser = argparse.ArgumentParser(__doc__)
    for name in ("data", "reference", "out", "storage"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    storage = args.storage.resolve()
    storage.mkdir(parents=True, exist_ok=True)
    if any(storage.iterdir()):
        parser.error("Choose a new isolated storage directory for this fresh evaluation")
    args.out.mkdir(parents=True, exist_ok=True)
    rules = json.loads((ROOT / "research_backend/app/midnight_rules.json").read_bytes())
    results = {}
    with server(ROOT, args.data.resolve(), storage) as cli:
        template = next(row["definition"] for row in checked(cli.get(API + "/templates")) if row["id"] == "midnight-fvg")
        before = business_counts(storage)
        for variant, mode in (("strict", "approved"), ("strict", "control"), ("baseline", "approved"), ("baseline", "control")):
            editable = {k: v for k, v in template.items() if k not in ("input_pin", "effective_configuration")}
            body = dict(editable, variant=variant, calendar_mode="archived" if mode == "approved" else "absent")
            saved = checked(cli.post(API, json=body))
            results[f"{variant}-{mode}"] = verify(cli, saved, mode, args.reference, rules, args.out)
            print(variant, mode, "verified", flush=True)
        after = business_counts(storage)
        assert before == after and not any(after.values()), (before, after)
        write_json(args.out / "parity.json", dict(results=results, before=before, after=after))


if __name__ == "__main__":
    main()
