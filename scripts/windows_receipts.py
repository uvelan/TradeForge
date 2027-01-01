"""Compare a complete Windows control and candidate from one workflow attempt.

Only upload identities, outcome summaries and timings to the comparator. Keep
the original JUnit and producer logs in their own diagnostic artifacts.
"""

import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

from . import verify_changes as runner

BACKENDS = tuple(f"backend-{n}" for n in range(6))
BROWSERS = ("browser-1", "browser-2", "browser-3")
SCHEDULE = {
    "control": runner.REPOSITORY_JOBS,
    **dict.fromkeys(BACKENDS, ("backend",)),
    **dict.fromkeys(BROWSERS, ("default",)),
    "recording": ("recording",),
    "replay": (*runner.BROWSERS[2:], "midnight-fixtures"),
    "smoke": ("build", "unit", "restart"),
}
ALLOWED = {
    "tests/test_terminal.py::test_duplicate_rejects_nonregular_artifact_without_opening":
        "POSIX FIFO fixture",
    **{f"research_backend/tests/test_t10_numerical_acceptance.py::test_recorded_numerical_chart_prefixes[{pair}]":
       "Set TRADEFORGE_T10_SOURCE_STORAGE to the original pinned archive storage root"
       for pair in ("EURUSD", "GBPUSD")},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(values, label):
    require(isinstance(values, list) and values and all(isinstance(x, str) and x for x in values),
            f"Missing {label}")
    require(len(set(values)) == len(values), f"Duplicate {label}")
    return set(values)


def identity():
    sha = runner.clean_head()
    require(sha == os.environ["GITHUB_SHA"], "Checkout differs from workflow")
    return {
        "sha": sha, "tree": runner.git("rev-parse", "HEAD^{tree}"),
        "locks": {key: sha256((runner.ROOT / key).read_bytes()).hexdigest() for key in runner.LOCKS},
        "run": os.environ["GITHUB_RUN_ID"], "attempt": os.environ["GITHUB_RUN_ATTEMPT"],
    }


def load(file):
    return json.loads(file.read_text(encoding="utf-8"))


def receipt(job, directory, result=None):
    """Reconcile per-suite raw evidence before it leaves the producer."""
    if job not in (*runner.BROWSERS, "backend"):
        require(result and result["job"] == job and result["status"] == "PASS" and result["exit_code"] == 0,
                f"{job}: missing command result")
        return {"status": "PASS", "exit_code": result["exit_code"], "seconds": result["seconds"]}
    xml = ElementTree.parse(directory / "tests.xml")
    cases = xml.findall(".//testcase")
    require(cases and not xml.findall(".//failure") and not xml.findall(".//error"), f"{job}: JUnit failure")
    if job == "backend":
        collection = load(directory / "collection.json")
        outcomes = load(directory / "outcomes.json")
        executed = outcomes["executed"]
        skips = outcomes["skips"]
        require(all(k in ALLOWED and reason == ALLOWED[k] for k, reason in skips.items()),
                "Unexpected pytest skip")
        require(sorted(s.get("message", "") for s in xml.findall(".//skipped")) ==
                sorted(ALLOWED[k] for k in skips), "JUnit skip mismatch")
    else:
        browser = load(directory / "browser.json")
        collection = browser["collected"]
        executed = browser["passed"]
        skips = {}
        require(browser["status"] == "passed" and not xml.findall(".//skipped"), f"{job}: browser failure")
    require(len(executed) == len(cases), f"{job}: JUnit count mismatch")
    return {"status": "PASS", "collection": collection, "executed": executed, "skips": sorted(skips)}


def fixture_digest(record):
    digest = record.get("fixture_digest")
    require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest),
            "Missing or invalid public fixture digest")
    return digest


def check_hours(hours):
    require(isinstance(hours, dict) and set(hours) == {"EURUSD", "GBPUSD"}, "Missing public hour outcome")
    for digest in hours.values():
        if digest is not None:
            fixture_digest({"fixture_digest": digest})


def public_pair(root, head):
    full = load(root / "public.json")
    complete = fixture_digest(full)
    fixed = load(root / "paired-public.json")
    cohort = fixture_digest(fixed)
    for report, name in ((full, "full"), (fixed, "fixed-95")):
        require(report["status"] == "PASS" and report["head"] == head and report["completed"]
                and report.get("reopened") is True and report.get("cohort") == name,
                "Missing verified public preview or wrong cohort")
        require(report.get("core_digest") == cohort, "Fixed sessions or catalog changed between previews")
    check_hours(full["hours"])
    missing = sorted(k for k, v in full["hours"].items() if v is None)
    require(full["coverage"]["sessions"] == 97 - len(missing) and
            sorted(row["symbol"] for row in full["coverage"]["missingHours"]) == missing,
            "Incomplete public hour accounting")
    require(fixed["hours"] == {} and fixed["coverage"]["sessions"] == 95 and
            fixed["coverage"]["missingHours"] == [], "Unexpected optional sessions in paired preview")
    return dict(public_head=head, fixture_digest=cohort, full_fixture_digest=complete, full_hours=full["hours"])


def compare_probes(records):
    left, right = records
    for row in records:
        check_hours(row["full_hours"])
        fixture_digest({"fixture_digest": row["full_fixture_digest"]})
    for key in left["full_hours"]:
        a, b = left["full_hours"][key], right["full_hours"][key]
        if a is not None and b is not None:
            require(a == b, "Conflicting public hour content")
    if left["full_hours"] == right["full_hours"]:
        require(left["full_fixture_digest"] == right["full_fixture_digest"], "Public preview drift")
    else:
        for row in records:
            missing = sorted(k for k, v in row["full_hours"].items() if v is None)
            print(row["group"], "full public preview", row["full_fixture_digest"], "optional hours missing", missing)


def compare(records, expected):
    """Use whole-run set equality, independent of either shard selection algorithm."""
    groups = {}
    fixtures = set()
    probes = []
    for row in records:
        group = row["group"]
        require(group in SCHEDULE and group not in groups, f"Unknown or duplicate producer {group}")
        require(row["identity"] == expected, f"{group}: wrong revision, inputs or attempt")
        require(row["status"] == "PASS", f"{group}: unsuccessful producer")
        if group in ("control", "smoke"):
            require(row.get("public_head") == expected["sha"], f"{group}: missing public data receipt")
            fixtures.add(fixture_digest(row))
            probes.append(row)
        jobs = row["jobs"]
        require(set(jobs) == set(SCHEDULE[group]), f"{group}: incomplete job manifest")
        for job, outcome in jobs.items():
            require(outcome["status"] == "PASS", f"{group}/{job}: unsuccessful job")
            if job not in (*runner.BROWSERS, "backend"):
                require(outcome.get("exit_code") == 0 and outcome.get("seconds", -1) >= 0,
                        f"{group}/{job}: missing execution evidence")
                continue
            collection = unique(outcome["collection"], f"{group}/{job} collection")
            actual = unique(outcome["executed"], f"{group}/{job} outcomes")
            if job == "backend":
                require(set(runner.LINUX_WORKERS) <= collection, "Missing Linux integration identities")
                require(set(ALLOWED) <= collection, "Missing required Windows fixture identities")
                portable = collection.difference(runner.LINUX_WORKERS)
                require(actual <= portable, "Unknown or Linux-only Windows outcome")
                if group == "control":
                    require(actual == portable, "Incomplete serial backend")
                require(outcome["skips"] == sorted(actual.intersection(ALLOWED)), "Backend skips differ")
            else:
                require(collection == actual and outcome["skips"] == [], f"{group}/{job}: browser skipped")
        groups[group] = jobs
    require(set(groups) == set(SCHEDULE), "Missing workflow producer")
    require(len(fixtures) == 1, "Control and smoke used different public fixtures")
    compare_probes(probes)
    control = groups.pop("control")
    totals = {}
    for job in runner.REPOSITORY_JOBS:
        producers = [jobs[job] for jobs in groups.values() if job in jobs]
        require(producers, f"No candidate for {job}")
        if job == "backend":
            for entry in producers:
                require(set(entry["collection"]) == set(control[job]["collection"]), "Backend collection changed")
        if job in (*runner.BROWSERS, "backend"):
            union = unique([test for entry in producers for test in entry["executed"]], f"{job} union")
            require(union == set(control[job]["executed"]), f"{job}: coverage differs")
            totals[job] = len(union)
        else:
            require(len(producers) == 1, f"Duplicate producer for {job}")
    return totals


def checked_results(results, expected):
    """Record a non-test job only when its actual subprocess completed successfully."""
    names = unique([r["job"] for r in results], "subprocess results")
    require(names == set(expected), "Missing or extra subprocess")
    for row in results:
        require(row["status"] == "PASS" and row["exit_code"] == 0 and row["argv"],
                f"{row['job']}: unsuccessful command")
        require(row["seconds"] >= 0, "Missing duration")


def publish(root, group):
    stamp = identity()
    names = SCHEDULE[group]
    base = root
    results = []
    if group == "control":
        base = root / "regression"
        report = load(base / "report.json")
        require(report["head"] == stamp["sha"] and report["locks"] == stamp["locks"] and
                report["status"] == "PASS" and report["mode"] == "windows-public",
                "Missing matched control")
        results = report["results"]
        checked_results(results, names)
    elif group not in BACKENDS:
        shard = BROWSERS.index(group) + 1 if group in BROWSERS else None
        results = [runner.execute(job, root, ports, 1, fixtures=True, browser_shard=shard)
                   for job, ports in zip(names, runner.allocate_ports(len(names)), strict=True)]
        runner.checkpoint(root / "results.json", {"results": results})
        checked_results(results, names)
    public = {}
    if group in ("control", "smoke"):
        public = public_pair(root, stamp["sha"])
    require(stamp == identity(), "Producer checkout changed")
    by_job = {row["job"]: row for row in results}
    jobs = {job: receipt(job, base if group in BACKENDS else base / job, by_job.get(job))
            for job in names}
    runner.checkpoint(root / "trial.json", dict(identity=stamp, group=group, status="PASS",
                                               jobs=jobs, **public))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--produce", choices=SCHEDULE)
    modes.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if args.produce:
        publish(Path(os.environ["TF_EVIDENCE"]), args.produce)
    else:
        require(os.environ["TF_CONTROL_RESULT"] == os.environ["TF_MATRIX_RESULT"] == "success",
                "Control or matrix failed, cancelled, skipped or incomplete")
        receipts = [load(file) for file in args.compare.glob("*/trial.json")]
        totals = compare(receipts, identity())
        print("All 13 verifier jobs covered. Matching IDs:", json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    main()
