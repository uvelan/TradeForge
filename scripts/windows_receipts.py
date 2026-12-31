"""Compare a complete Windows control and candidate from one workflow attempt.

Only upload identities, outcome summaries and timings to the comparator. Keep
the original JUnit and producer logs in their own diagnostic artifacts.
"""

import json
import os
from hashlib import sha256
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


def receipt(job, directory):
    """Reconcile per-suite raw evidence before it leaves the producer."""
    if job not in (*runner.BROWSERS, "backend"):
        return {"status": "PASS"}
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


def compare(records, expected):
    """Use whole-run set equality, independent of either shard selection algorithm."""
    groups = {}
    for row in records:
        group = row["group"]
        require(group in SCHEDULE and group not in groups, f"Unknown or duplicate producer {group}")
        require(row["identity"] == expected, f"{group}: wrong revision, inputs or attempt")
        require(row["status"] == "PASS", f"{group}: unsuccessful producer")
        jobs = row["jobs"]
        require(set(jobs) == set(SCHEDULE[group]), f"{group}: incomplete job manifest")
        for job, outcome in jobs.items():
            require(outcome["status"] == "PASS", f"{group}/{job}: unsuccessful job")
            if job not in (*runner.BROWSERS, "backend"):
                continue
            collection = unique(outcome["collection"], f"{group}/{job} collection")
            actual = unique(outcome["executed"], f"{group}/{job} outcomes")
            if job == "backend":
                require(set(runner.LINUX_WORKERS) <= collection, "Missing Linux integration identities")
                portable = collection.difference(runner.LINUX_WORKERS)
                require(actual <= portable, "Unknown or Linux-only Windows outcome")
                if group == "control":
                    require(actual == portable, "Incomplete serial backend")
                require(outcome["skips"] == sorted(actual.intersection(ALLOWED)), "Backend skips differ")
            else:
                require(collection == actual and outcome["skips"] == [], f"{group}/{job}: browser skipped")
        groups[group] = jobs
    require(set(groups) == set(SCHEDULE), "Missing workflow producer")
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
