"""Pytest plugin for exact hosted collection, shard assignment and outcome checks."""
import json
import os
from pathlib import Path

import pytest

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
    reference=json.loads(Path(os.environ["TF_COLLECTION"]).read_text(encoding="utf8"))
    assert sorted(identities)==reference, "Collection changed"
    module_names=sorted({node.split("::",1)[0] for node in reference})
    suite=os.environ.get("SUITE","")
    if suite == "backend" or suite.startswith("backend-"):
        shard = 0 if suite == "backend" else int(suite.split("-")[1])
        assert 0 <= shard < 6
        # Keep all optional runtimes on the runner with the pinned workers and PG16.
        special = {"research_backend/tests/test_research_lean.py",
                   "research_backend/tests/test_research_nautilus.py",
                   "tests/test_research_restore.py"}
        assert special.issubset(module_names), "Missing required integration modules"
        module_names = [name for name in module_names if name not in special][shard::6]
        if shard == 0:
            module_names.extend(sorted(special))
        selected, other = [], []
        assigned = set(module_names)
        for item in items:
            (selected if item.nodeid.split("::", 1)[0] in assigned else other).append(item)
        config.hook.pytest_deselected(items=other)
        items[:] = selected
    modules=set(module_names)
    expected.update(node for node in reference if node.split("::",1)[0] in modules)


def pytest_runtest_logreport(report):
    if report.when=="call" or report.skipped:
        seen[report.nodeid]=seen.get(report.nodeid,0)+1
    if report.skipped:
        skips[report.nodeid]=str(report.longrepr)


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
            or any(allowed[key] not in reason for key,reason in skips.items())):
        print("Identity or skip mismatch",expected-set(seen),set(seen)-expected,skips)
        session.exitstatus=1
