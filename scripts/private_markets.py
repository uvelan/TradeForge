"""Private Windows acceptance. Only local evidence contains diagnostic detail."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

from scripts import verification_sources as sources
from scripts import verify_changes as runner


PHASES = {
    "backend": {"tests": ["test_recorded_numerical_chart_prefixes[EURUSD]",
                          "test_recorded_numerical_chart_prefixes[GBPUSD]"]},
    "paired": {"capture": ["verified local M5 comparison follows the selected instruments and frozen cutoff"],
               "reopen": ["saved lessons reopen with the same ordered archives and image after API restart"]},
    "midnight": {
        "historical": ["saved versions evaluate original quotes with their own calendar and reopen the exact decision",
                       "shows archive coverage and costs for each empty session on run and reopen"],
        "relocated": ["identical archived inputs at a second path retain run identity and the historical label"],
        **{phase: [f"journal restores the drawn {session}/baseline execution on both timeframes"
                   for session in ("AUDUSD/2026-09-22", "GBPUSD/2026-06-03")]
           for phase in ("save", "review")},
    },
}


def verify_results(job, folder):
    counts = {}
    for phase, expected in PHASES[job].items():
        cases = ET.parse(folder / (phase + ".xml")).findall(".//testcase")
        names = [case.get("name", "") for case in cases]
        if sorted(names) != sorted(expected) or any(
            case.find(tag) is not None for case in cases for tag in ("skipped", "error", "failure")
        ):
            raise ValueError(f"Missing, duplicate, skipped or failed private case in {job}/{phase}")
        counts[phase] = len(cases)
    return counts


def independent_roots(out):
    roots, errors = {}, {}
    for job, key in runner.SOURCES.items():
        try:
            roots[job] = sources.source_root(job)
        except (OSError, ValueError, RuntimeError):
            errors[job] = key + (" unavailable" if os.environ.get(key) else " unset")
    for job, root in roots.items():
        if out.is_relative_to(root) or root.is_relative_to(out):
            raise ValueError("Separate evidence and private inputs")
        for other, target in roots.items():
            if job != other and root.is_relative_to(target):
                errors[job] = errors[other] = "Use independent private snapshots"
        for target in (runner.ROOT, *(Path(os.environ[k]).resolve() for k in
                       ("TRADEFORGE_STORAGE", "TRADEFORGE_DATA_DIR") if os.environ.get(k))):
            if root.is_relative_to(target) or target.is_relative_to(root):
                errors[job] = "Keep snapshots outside the checkout and operating profile"
    return errors


def main(out, expected_sha=None):
    out = out.resolve()
    if out.is_relative_to(runner.ROOT):
        raise ValueError("Evidence must be outside the checkout")
    errors = independent_roots(out)
    out.mkdir(parents=True, exist_ok=False)
    report = dict(head=runner.clean_head(), mode="private-only", results=[], status="INCOMPLETE",
                  source_preflight={}, source_final={}, inventories={}, inventory_final={})
    path = out / "report.json"
    runner.checkpoint(path, report)
    try:
        if expected_sha and report["head"] != expected_sha:
            raise ValueError("Private checkout differs from requested SHA")
        runner.dependencies(runner.FULL)
        report["locks"] = {p: sha256((runner.ROOT / p).read_bytes()).hexdigest() for p in runner.LOCKS}
        for job in runner.SOURCES:
            if job in errors:
                continue
            try:
                receipt = runner.preflight([job], out)[job]
                report["inventories"][job] = sources.snapshot_inventory(job)
                report["source_preflight"][job] = receipt
            except (ValueError, OSError) as exc:
                errors[job] = str(exc)
        runner.checkpoint(path, report)
        for job, ports in zip(runner.SOURCES, runner.allocate_ports(len(runner.SOURCES)), strict=True):
            if job in errors:
                row = dict(job=job, status="BLOCKED", reason=errors[job])
            else:
                receipt = report["source_preflight"][job]
                row = runner.execute(job, out, ports, 1, receipt, private_only=True)
                if row["status"] == "PASS":
                    try:
                        row["phases"] = verify_results(job, out / job)
                        row["tests"] = sum(row["phases"].values())
                    except (OSError, ValueError, ET.ParseError) as exc:
                        row.update(status="FAIL", reason=str(exc))
            report["results"].append(row)
            runner.checkpoint(path, report)
        # Revisit all inputs after the last consumer, including on job failure.
        for row in report["results"]:
            job = row["job"]
            if job not in report["source_preflight"]:
                continue
            try:
                report["source_final"][job] = runner.inspect_source(job, report["source_preflight"][job])
                final = sources.snapshot_inventory(job)
                report["inventory_final"][job] = final
                if final != report["inventories"][job]:
                    raise ValueError("Snapshot inventory changed during acceptance")
            except (ValueError, OSError) as exc:
                row.update(status="FAIL", integrity_error=str(exc))
        if runner.clean_head() != report["head"]:
            raise ValueError("HEAD changed during private checks")
        report["status"] = runner.verdict(report["results"])
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        report.update(status="FAIL" if runner.verdict(report["results"]) == "FAIL" else "BLOCKED",
                      reason=str(exc))
    runner.checkpoint(path, report)
    for row in report["results"]:
        print(row["job"], row["status"], row.get("tests", 0))
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["status"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expected-sha")
    args = parser.parse_args()
    raise SystemExit(main(args.out, args.expected_sha))
