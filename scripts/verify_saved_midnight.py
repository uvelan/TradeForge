"""Run saved Midnight versions via HTTP and compare every frozen field at native precision."""
import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path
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
    with closing(sqlite3.connect((storage / "research/tradeforge.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        return {table: db.execute(f"select count(*) from {table}").fetchone()[0]
                for table in ("trades", "journal_entries", "plan_paper_events", "midnight_operator_decisions")}


def checked(response):
    if response.is_error:
        raise RuntimeError(f"{response.status_code} {response.request.url}: {response.text[:1400]}")
    return response.json()


def definition_for_reference(template, variant, mode):
    """Reproduce the recorded input version even when a newer template is available."""
    if variant not in ("strict", "baseline") or mode not in ("approved", "control"):
        raise ValueError("Unknown frozen workflow")
    pin = json.loads((DOCS / mode / "receipt.json").read_bytes())["run"]
    editable = {k: v for k, v in template.items() if k not in ("input_pin", "effective_configuration")}
    return dict(editable, variant=variant, input_pin=pin,
                calendar_mode="archived" if mode == "approved" else "absent")


def requested_version(saved, variant, mode):
    definition = saved["definition"]
    expected = definition_for_reference({}, variant, mode)
    for key in ("input_pin", "variant", "calendar_mode"):
        if canonical(definition[key]) != canonical(expected[key]):
            raise ValueError("Saved workflow does not match its frozen input scope")
    return saved


def case_receipt(case, reference, differences, *, proofs=None):
    """A diagnostic may continue counting drift. Never mark a difference as exact."""
    if differences is None:
        return compare(case, reference, reference["id"])
    fields = {key: case[key] for key in reference}
    if canonical(fields) != canonical(reference):
        label = "other"
        if (reference.get("first_blocker") == "SESSION_END" and fields.get("first_blocker") == "NO_RETEST"
                and reference.get("events") and reference["events"][-1].get("state") == "unfilled"
                and reference["events"][-1].get("reason") == "SESSION_END"):
            earlier = reference["events"]
            expected = dict(reference, first_blocker="NO_RETEST",
                            events=[*earlier[:-1], dict(earlier[-1], reason="NO_RETEST")])
            if canonical(fields) == canonical(expected):
                label = "pending_expiry_reason"
        differences[label] += 1
        if proofs is not None:
            proofs.append(dict(sample_sha256=digest([reference["session"], reference["id"]]),
                               difference=label, archive_sha256=digest(reference), observed_sha256=digest(fields)))
    return digest(fields)


def verify_run(result, saved, symbol, day):
    definition = saved["definition"]
    expected = {key: saved[key] for key in ("strategy_id", "version", "version_id", "configuration_fingerprint")}
    expected.update({key: definition[key] for key in ("method", "variant", "calendar_mode", "input_pin")})
    expected.update(symbol=symbol, day=str(day), input_kind="historical",
                    evaluator_version=1, authority="HISTORICAL_SIMULATION")
    if canonical({key: result[key] for key in expected}) != canonical(expected) or result["run_id"] != digest(expected):
        raise ValueError("Run does not match the requested historical session")
    if canonical(result["effective_configuration"]) != canonical(definition["effective_configuration"]):
        raise ValueError("Configuration changed")


def verify(cli, definition, mode, reference, rules, out, *, diagnose=False, proofs=None):
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions")
    differences = Counter() if diagnose else None
    variant = definition["definition"]["variant"]
    receipt, sessions, candidates = frozen(reference, mode)
    if canonical(definition["definition"]["input_pin"]) != canonical(receipt["run"]):
        raise ValueError("Saved inputs differ from the frozen reference")
    by_case = {c["id"]: c for c in candidates if c["variant"] == variant}
    assert len(by_case) == sum(c["variant"] == variant for c in candidates)
    by_day = {(s["symbol"], s["day"]): s for s in sessions if s["variant"] == variant}
    seen = set()
    visited = set()
    assert len(by_day) == sum(s["variant"] == variant for s in sessions)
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
            verify_run(result, definition, symbol, day)
            assert (symbol, str(day)) not in visited
            visited.add((symbol, str(day)))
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
                locator = urlsplit(case["strategy_replay"])
                assert not (locator.scheme or locator.netloc or locator.fragment) and locator.path == "/"
                query = parse_qs(locator.query, keep_blank_values=True, strict_parsing=True)
                assert set(query) == {"at", "case", "strategy_run", "run", "strategy", "version", "midnight"}
                assert query["midnight"] == [f"{symbol}/{day}/{variant}"]
                assert case["inspect_at"] == inspect_at and query["at"] == [str(inspect_at)]
                assert query["case"] == [cid] and query["strategy_run"] == [run_id]
                assert query["run"] == [receipt["run"]["id"]] and query["strategy"] == [definition["strategy_id"]]
                assert query["version"] == [str(definition["version"])]
                assert case["strategy_run_id"] == run_id
                assert by_case[cid]["session"] == f"{symbol}/{day}/{variant}"
                case_hash = case_receipt(case, by_case[cid], differences, proofs=proofs)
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
    assert visited == set(by_day)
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
                duplicate_cases=0, missing_cases=0, extra_cases=0, mismatched_cases=sum((differences or {}).values()),
                differences=dict(differences or {}),
                projection_sha256=digest([[s[0], s[1], s[-1]] for s in runs] + [r[1:] for r in rows]),
                holdout_net_R=sum(x[2] for x in sorted(holdout)) if holdout else None)


def main():
    if not __debug__:
        raise RuntimeError('Verification requires Python assertions')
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
            body = definition_for_reference(template, variant, mode)
            saved = requested_version(checked(cli.post(API, json=body)), variant, mode)
            results[f"{variant}-{mode}"] = verify(cli, saved, mode, args.reference, rules, args.out)
            print(variant, mode, "verified", flush=True)
        after = business_counts(storage)
        assert before == after and not any(after.values()), (before, after)
        write_json(args.out / "parity.json", dict(results=results, before=before, after=after))


if __name__ == "__main__":
    main()
