"""Merge route observations while preserving checked scope and original artifacts."""
import collections
import csv
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

out = Path(__file__).resolve().parent
root = out.parent


def read_json(path):
    return json.loads((out / path).read_text(encoding="utf-8-sig"))


operations = list(csv.DictReader((out / "operations.csv").open(encoding="utf-8-sig")))
index = {row["Operation ID"]: row for row in operations}
patterns = sorted(
    ((row["Method"], re.compile(re.sub(r"\\\{[^{}]+\\\}", r"[^/]+", re.escape(row["Entry path"]))), oid)
     for oid, row in index.items()),
    key=lambda entry: index[entry[2]]["Entry path"].count("{"),
)
observations = collections.defaultdict(list)


def lookup(method, path):
    path = urlsplit(path).path
    return next((oid for verb, regex, oid in patterns if method == verb and regex.fullmatch(path)), None)


def add(oid, status, kind, file, label, checked=False, line=None, body_assertion=False):
    assert oid in index, (oid, label)
    item = dict(status=status, kind=kind, file=file, label=label, checked=checked)
    if line is not None:
        item["line"] = line
    if body_assertion:
        item["body_assertion"] = True
    if item not in observations[oid]:
        observations[oid].append(item)


for item in read_json("probe.json")["checks"]:
    add(lookup(item["method"],item["route"]), item["actual"], "original probe", "probe.json",
        item["label"], item["pass_"])
for item in read_json("route-smoke.json"):
    add(lookup(item["method"],item["path"]),item["status"],"mounted probe","route-smoke.json",
        item["label"],item["contract_verified"],body_assertion=item["assertion"]=="status and response field")

test_logs = ["../coordinator/test-route-hits.json"]
test_logs.extend(str(path.relative_to(out)).replace("\\","/")
                 for path in sorted(out.glob("route-tests-*/test-route-hits.json")))
for path in test_logs:
    for item in read_json(path):
        assert index[item["id"]]["Entry path"] == item["route"]
        for status in item["status"]:
            add(item["id"], status, "passing test", path, item["node"])

workflow_access_log = "../workflow/archived-pass.log"
access = re.compile(r'"(GET|POST|PATCH|PUT|DELETE) (\S+) HTTP/1\.1" (\d{3}) ')
for line, text in enumerate((out / workflow_access_log).read_text(encoding="utf-8-sig").splitlines(),1):
    if match := access.search(text):
        method,path,status = match.groups()
        if oid := lookup(method,path):
            add(oid,int(status),"workflow server access",workflow_access_log,path.split("?",1)[0],line=line)

# Correlate explicitly asserted route identities with persisted workflow responses.
for method,path,status,file,label in (
    ("GET","/research/api/replay/sessions/missing/london-range",200,"../workflow/archived-pass.json","London range receipt with source pins and the archived no-setup date"),
    ("GET","/research/api/chart-snapshots/missing",200,"../workflow/archived-pass.json","Saved snapshot matched after process restart"),
    ("POST","/research/api/paper/plans/missing/actions",200,"../workflow/paper-receipt.json","Paper submit/reduce/close events and exact ledger reconciliation"),
    ("GET","/research/api/paper/plans/missing",200,"../workflow/paper-receipt.json","Restart persisted the paper ledger"),
    ("POST","/research/api/market/import/reviewed",200,"../workflow/recorded-backtest.log","Reviewed allowlist import completes before recorded strategy replay"),
    ("POST","/research/api/historical-strategy-runs/v1/validate",422,"strategy-evaluator.json","Unsupported family rearm rejected during validation"),
    ("POST","/research/api/historical-strategy-runs/v1",422,"strategy-evaluator.json","Unsupported family rearm rejected at enqueue"),
    ("POST","/research/api/market/import/bi5",200,"recorded-backtest.json","Both genuine BI5 input receipts match raw source"),
    ("POST","/research/api/backtest/runs",201,"recorded-backtest.json","Genuine tick calculation saved and reconciled"),
    ("GET","/research/api/backtest/runs/missing",200,"recorded-backtest.json","Genuine tick result reopened identically"),
    ("GET","/research/api/backtest/runs/missing/trades/0/quotes",200,"recorded-backtest.json","Exact source-ordinal page IDs, prices and count"),
):
    add(lookup(method,path),status,"reconciled receipt",file,label,True,body_assertion=True)

failures = {
    lookup("GET","/research/api/backtest"):"BE-F01 and BE-F02. Both reproduced against raw market data.",
    lookup("POST","/research/api/backtest/runs"):"BE-F01 persists the one-bar expiry error in the saved snapshot.",
    lookup("GET","/research/api/backtest/runs/missing"):"BE-F01 saved OHLC snapshot preserves incorrect result. Stored tick receipt reopens intact.",
}
summary = collections.Counter()
sources = collections.defaultdict(set)
fields = ("Operation ID","Capability ID","Owner","Method","Entry path","Intended handler",
          "Coverage","Behavior","Observed statuses","Evidence","Disposition")
with (out/"route-coverage.csv").open("w",encoding="utf-8",newline="") as file:
    writer = csv.DictWriter(file,fields)
    writer.writeheader()
    for operation in operations:
        oid = operation["Operation ID"]
        found = observations.get(oid,[])
        for item in found:
            sources[item["kind"]].add(oid)
        positive = any(200 <= item["status"] < 400 for item in found)
        verified = any(item["checked"] for item in found)
        full = any(200 <= item["status"] < 400 and (item["kind"] in ("passing test","reconciled receipt","original probe")
                                or item.get("body_assertion")) for item in found)
        coverage = "runtime exercised" if full else "partial" if found else "source only"
        behavior = "fail" if oid in failures else "pass" if verified else "indeterminate"
        if oid in failures:
            disposition = failures[oid]
        elif verified:
            disposition = ("Checked contract or reconciled receipt in the linked evidence." if positive else
                           "Expected rejection verified. Successful operation path remains unverified.")
        elif found:
            disposition = ("Requests observed in passing tests or the workflow server. Response status alone "
                           "does not independently verify this operation's result.")
        else:
            disposition = "Registered operation. No matching runtime receipt."
        summary[(coverage,behavior)] += 1
        writer.writerow(dict({key:operation[key] for key in fields[:6]},Coverage=coverage,Behavior=behavior,
                             **{"Observed statuses":", ".join(map(str,sorted({r["status"] for r in found}))),
                                "Evidence":"; ".join(dict.fromkeys(
                                    item["file"]+(f"#L{item['line']}" if "line" in item else "")
                                    for item in found)),
                                "Disposition":disposition}))
summary_artifact = dict(registered=len(index), observed=len(observations), unobserved=len(index)-len(observations),
                        by_source={kind:len(ids) for kind,ids in sources.items()},
                        by_disposition=[dict(coverage=k[0],behavior=k[1],count=v) for k,v in sorted(summary.items())],
                        observations=dict(sorted(observations.items())))
(out/"route-coverage-detail.json").write_text(json.dumps(summary_artifact,indent=2)+"\n",encoding="utf-8")
print(json.dumps({k:v for k,v in summary_artifact.items() if k!="observations"},indent=2))


