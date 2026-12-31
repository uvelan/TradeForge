"""Pytest plugin for exact hosted collection, shard assignment and outcome checks."""
import json
import os
from pathlib import Path

import pytest

from scripts.verify_changes import LINUX_WORKERS

seen = {}
skips = {}
expected = set()


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(session, config, items):
    identities=[item.nodeid for item in items]
    assert len(set(identities)) == len(identities), "Duplicate test identity"
    if config.option.collectonly:
        Path(os.environ["TF_COLLECTION"]).write_text(json.dumps(sorted(identities)), encoding="utf8")
        return
    suite=os.environ.get("SUITE","")
    public = os.name=="nt" and suite=="windows-public"
    if public:
        reference=sorted(identities)
        Path(os.environ["TF_COLLECTION"]).write_text(json.dumps(reference),encoding="utf8")
    else:
        reference=json.loads(Path(os.environ["TF_COLLECTION"]).read_text(encoding="utf8"))
        assert sorted(identities)==reference, "Collection changed"
    windows = public or (os.name=="nt" and suite.startswith("backend-"))
    assigned = assignment(reference, suite, windows=windows)
    expected.update(assigned)
    # The Windows push workflow loads tf_shard, which slices whole modules itself.
    # Leave sibling tests in place until that plugin has computed the module order.
    external_shard = windows and not public
    selected, other = [], []
    for item in items:
        keep = item.nodeid not in LINUX_WORKERS if external_shard else item.nodeid in assigned
        (selected if keep else other).append(item)
    config.hook.pytest_deselected(items=other)
    items[:] = selected


def assignment(reference, suite, *, windows):
    nodes = set(reference)
    assert len(nodes)==len(reference) and nodes, "Empty or duplicate collection"
    if suite not in ("backend", "windows-public") and not suite.startswith("backend-"):
        return nodes
    assert set(LINUX_WORKERS) <= nodes, "Missing required integration test"
    modules = sorted({node.split("::",1)[0] for node in nodes})
    special = {node.split("::",1)[0] for node in LINUX_WORKERS}
    if windows:
        nodes.difference_update(LINUX_WORKERS)
        assert special <= {n.split("::",1)[0] for n in nodes}, "Missing portable sibling tests"
        if suite == "windows-public":
            return nodes
    shard = 0 if suite == "backend" else int(suite.split("-")[1])
    assert 0 <= shard < 6
    if windows:
        assigned = set(modules[shard::6])
    else:
        assigned = set([m for m in modules if m not in special][shard::6])
        if shard == 0:
            assigned.update(special)
    return {node for node in nodes if node.split("::",1)[0] in assigned}


def pytest_runtest_logreport(report):
    if report.when=="call" or report.skipped:
        seen[report.nodeid]=seen.get(report.nodeid,0)+1
    if report.skipped:
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        skips[report.nodeid] = reason.removeprefix("Skipped: ")


def pytest_sessionfinish(session,exitstatus):
    if exitstatus or session.config.option.collectonly:
        return
    allowed={"research_backend/tests/test_t10_numerical_acceptance.py::test_recorded_numerical_chart_prefixes["+s+"]":
             "Set TRADEFORGE_T10_SOURCE_STORAGE to the original pinned archive storage root"
             for s in ("EURUSD","GBPUSD")}
    if os.name=="nt":
        allowed["tests/test_terminal.py::test_duplicate_rejects_nonregular_artifact_without_opening"]="POSIX FIFO fixture"
    receipt=dict(executed=sorted(seen),skips=skips)
    Path(os.environ["TF_COLLECTION"]).with_name("outcomes.json").write_text(json.dumps(receipt),encoding="utf8")
    if (seen!=dict.fromkeys(expected,1) or set(skips)!=expected.intersection(allowed)
            or any(allowed[key] != reason for key,reason in skips.items())):
        print("Identity or skip mismatch",expected-set(seen),set(seen)-expected,skips)
        session.exitstatus=1
