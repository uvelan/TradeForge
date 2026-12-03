import collections
import json
import re
from pathlib import Path

root = Path(__file__).parent


def lines(name):
    return (root / name).read_text(encoding="utf-8-sig").splitlines()


ids = [line for line in lines("pytest-collected.txt")
       if re.match(r"^(tests|research_backend/tests)/.*::", line)]
assert len(ids) == len(set(ids)) == 1332

initial_path = "pytest.txt"
progress = "".join(m[1] for line in lines(initial_path)
                   if (m := re.fullmatch(r"([.sFxXE]+)\s+\[\s*\d+%\]", line)))
assert len(progress) == 864, len(progress)
marks = {".": "PASSED", "s": "SKIPPED", "F": "FAILED",
         "E": "ERROR", "x": "XFAIL", "X": "XPASS"}
outcomes = [dict(test=test, outcome=marks[mark], log=initial_path)
            for test, mark in zip(ids, progress)]

for start, end in ((864, 1020), (1020, 1176), (1176, 1332)):
    log = f"pytest-{start}-{end}.txt"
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
        retest = "Passed in the separate pinned-archive run using the retained input."
    else:
        raise ValueError(f"Unresolved skip reason: {item['test']}")
    skips.append(dict(**item, reason=reason, pinned_retest=retest))
artifact = dict(collected=len(ids), summary={status: summary[status] for status in marks.values()},
                skips=skips, outcomes=outcomes)
(root / "pytest-combined.json").write_text(json.dumps(artifact, indent=2)+"\n", encoding="utf-8")
print(json.dumps({"collected": artifact["collected"], "summary": artifact["summary"],
                  "skips": skips}, indent=2))


