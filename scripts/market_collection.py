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
    if suite.startswith("backend-"):
        module_names=module_names[int(suite.split("-")[1])::6]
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
