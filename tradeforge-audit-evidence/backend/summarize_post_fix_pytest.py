import collections
import json
import re
from pathlib import Path

root = Path(__file__).parent


def lines(name):
    return (root / name).read_text(encoding="utf-8-sig").splitlines()


ids = [line for line in lines("post-fix-pytest-collected.txt")
       if re.match(r"^(tests|research_backend/tests)/.*::", line)]
assert len(ids) == len(set(ids)) == 1338

marks = {".": "PASSED", "s": "SKIPPED", "F": "FAILED",
         "E": "ERROR", "x": "XFAIL", "X": "XPASS"}
outcomes = []

for start, end in ((0, 300), (300, 650), (650, 1000), (1000, 1338)):
    log = f"post-fix-pytest-{start}-{end}.txt"
    content = lines(log)
    matches = [m for line in content if (m := re.fullmatch(
        r"((?:tests|research_backend/tests)/.*::.*) (PASSED|SKIPPED|FAILED|ERROR|XFAIL|XPASS)"
        r"(?:(?: \([^)]*\))?\s+\[\s*\d+%\]|ge)", line))]
    actual_ids = [m[1] for m in matches]
    assert actual_ids == ids[start:end], (log, len(actual_ids), actual_ids[:3], actual_ids[-3:])
    assert "deselected" in content[-1] and "in" in content[-1], log
    counts = collections.Counter(m[2] for m in matches)
    for status, count in counts.items():
        assert re.search(rf"\b{count} {status.lower()}\b", content[-1]), (log, status, count)
    outcomes.extend(dict(test=m[1], outcome=m[2], log=log) for m in matches)

assert [record["test"] for record in outcomes] == ids
final_ids = [line for line in lines("post-fix-final-collected.txt")
             if re.match(r"^(tests|research_backend/tests)/.*::", line)]
assert len(final_ids) == len(set(final_ids)) == 1340
added = set(final_ids) - set(ids)
expected_added = {
    f"research_backend/tests/test_strategy_definitions.py::test_catalog_exposes_only_supported_strategy_literals[{version}]"
    for version in (1, 2)
}
assert added == expected_added
assert [test for test in final_ids if test not in added] == ids
catalog_log = "post-fix-catalog-tests.txt"
assert re.match(r"2 passed\b",lines(catalog_log)[-1])
by_id = {item["test"]: item for item in outcomes}
by_id.update({test:dict(test=test,outcome="PASSED",log=catalog_log) for test in added})
outcomes = [by_id[test] for test in final_ids]

summary = collections.Counter(record["outcome"] for record in outcomes)
skips = []
for item in outcomes:
    if item["outcome"] != "SKIPPED":
        continue
    if item["test"] == "tests/test_terminal.py::test_duplicate_rejects_nonregular_artifact_without_opening":
        reason = "POSIX FIFO fixture. Windows lacks os.mkfifo."
        retest = None
    elif item["test"].startswith("research_backend/tests/test_t10_numerical_acceptance.py::"):
        reason = "TRADEFORGE_T10_SOURCE_STORAGE is unset for the default-suite run."
        retest = "See post-fix-pytest-pinned.txt for the explicit retained-source run."
    else:
        raise ValueError(f"Unresolved skip reason: {item['test']}")
    skips.append(dict(**item, reason=reason, pinned_retest=retest))
artifact = dict(collected=len(final_ids), summary={status: summary[status] for status in marks.values()},
                skips=skips, outcomes=outcomes)
(root / "post-fix-pytest-combined.json").write_text(json.dumps(artifact, indent=2)+"\n", encoding="utf-8")
print(json.dumps({"collected": artifact["collected"], "summary": artifact["summary"],
                  "skips": skips}, indent=2))




