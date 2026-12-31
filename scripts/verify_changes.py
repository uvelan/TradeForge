"""Run offline TradeForge verification against a previously tested Git baseline."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from time import monotonic
import xml.etree.ElementTree as ET

if __package__:
    from .dependency_profiles import PYTHON_LOCKS, profile
    from .verification_sources import SOURCES, inspect_source, preflight
else:
    from dependency_profiles import PYTHON_LOCKS, profile
    from verification_sources import SOURCES, inspect_source, preflight

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "frontend"
BROWSERS = ("default", "recording", "availability", "receipt", "playback",
            "bookmarks", "recorded-clock", "mt5-clock")
FULL = ("default", "backend", "unit", "build", "restart", *BROWSERS[1:], "paired", "midnight")
REPOSITORY_JOBS = tuple(job for job in FULL if job not in {"paired", "midnight"}) + ("midnight-fixtures",)
LINUX = REPOSITORY_JOBS
# The Linux backend runner installs the isolated workers and disposable PG16.
# These exact identities must run there. Other tests in their modules run on both platforms.
LINUX_WORKERS = (
    "research_backend/tests/test_research_lean.py::test_real_lean_uses_the_exchange_clock_action_and_fee_boundaries",
    "research_backend/tests/test_research_lean.py::test_legacy_scheduled_mode_still_consumes_native_orders",
    "research_backend/tests/test_research_nautilus.py::test_real_nautilus_bar_events_and_market_fills",
    "tests/test_research_restore.py::test_consistent_pg_dump_interruption_retry_and_post_restore_accounting",
)
RECORDER = ("recording_engine", "recording_candles", "recording_leases",
            "dense_recording", "recorder_worker", "tick_recording", "quote_recording", "recording_watch")
SELF_TEST = "tests/test_verify_changes.py"
LOCKS = (*PYTHON_LOCKS, "frontend/package-lock.json", "frontend/package.json")


def select(paths, full=False):
    """Only narrow the plan for known, independent changes. Union all selected checks."""
    if full:
        return "full", FULL
    jobs = {}
    for path in paths:
        if path in {"docs/MARKET_DATA_WINDOWS.md", "docs/LOCAL_VERIFICATION.md",
                    "docs/RECORDING_SIGNAL_MONITOR.md", "README.md"}:
            continue
        if path in {"scripts/verify_changes.py", SELF_TEST}:
            checks = ("runner", "offline", "recording")
        elif path in {"frontend/comparison-e2e/recorded-pair.spec.ts",
                      "frontend/comparison-e2e/reopen.spec.ts", "scripts/verify_paired_snapshot_restart.py"}:
            checks = ("paired",)
        elif path.startswith("frontend/recording-e2e/") or path in {
            "frontend/src/RecordingHub.tsx", "frontend/src/RecordingSchedule.tsx", "frontend/src/recordingHub.css",
            "frontend/src/RecordingWatch.tsx", "frontend/src/recordingWatch.css",
        }:
            checks = ("recording", "offline", "unit", "build")
        elif path in {"scripts/verify_recording_engine.py", "research_backend/app/recording_engine.py",
                      "research_backend/app/recording_hub.py", "research_backend/tests/test_recording_engine.py",
                      "research_backend/app/recording_watch.py", "research_backend/app/recording_alerts.py",
                      "research_backend/tests/test_recording_watch.py"}:
            checks = ("recorder-backend", "restart", "recording", "offline")
        elif path == "frontend/e2e/quote-recording-offline.spec.ts":
            checks = ("offline",)
        else:
            return "full", FULL
        jobs.update(dict.fromkeys(checks))
    return ("targeted" if jobs else "diff-only"), tuple(jobs)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def clean_head():
    if git("status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("Use a clean worktree. Local edits cannot be attributed to a commit.")
    return git("rev-parse", "HEAD")


def changes(base, head):
    base = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}")
    git("merge-base", "--is-ancestor", base, head)
    # Both sides of renames must participate in selection.
    paths = subprocess.check_output(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, head, "--"], cwd=ROOT
    ).decode("utf-8").split("\0")[:-1]
    if not paths:
        raise ValueError("No changes relative to that baseline. Use --full to retest HEAD.")
    return base, paths



def verify_chromium():
    # The default headless shell may differ from chromium.executablePath().
    # Exercise the pinned package's real launcher without navigating or installing.
    probe = (
        "require('./node_modules/@playwright/test').chromium.launch({headless:true})"
        ".then(browser => browser.close()).catch(error => {console.error(error.message); process.exitCode=1})"
    )
    try:
        subprocess.run(["node", "-e", probe], cwd=UI, check=True, timeout=45)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Locked Chromium could not launch. In frontend run "
            "node node_modules/@playwright/test/cli.js install chromium and verify OS dependencies."
        ) from exc


def dependencies(jobs, *, without_mt5=False):
    if not jobs:
        return
    from packaging.markers import Marker

    verification = bool(set(jobs) & {"runner", "backend", "recorder-backend"})
    pins = profile(ROOT, verification=verification, public=without_mt5)
    for name, (pinned, marker, _) in pins.items():
        if marker and not Marker(marker).evaluate():
            continue
        try:
            installed_version = version(name)
        except PackageNotFoundError:
            installed_version = None
        if installed_version != pinned:
            role = "verification" if verification else "runtime"
            raise ValueError(f"Reinstall the locked {role} profile. Expected {name}=={pinned}")
    if set(jobs) <= {"runner", "backend", "recorder-backend", "restart"}:
        return
    if not shutil.which("node") or not shutil.which("npm"):
        raise ValueError("Install Node and npm")
    lock = json.loads((UI / "package-lock.json").read_text())["packages"]
    package = json.loads((UI / "package.json").read_text())
    for key in ("dependencies", "devDependencies"):
        if lock[""][key] != package[key]:
            raise ValueError("package.json and package-lock.json disagree")
        for name, pin in package[key].items():
            resolved = lock.get(f"node_modules/{name}", {}).get("version")
            if not resolved or resolved != pin:
                raise ValueError(f"Resolved version for {name} must match exact pin {pin}")
    installed = json.loads((UI / "node_modules/.package-lock.json").read_text())["packages"]
    for path, expected in lock.items():
        if not path or (expected.get("optional") and path not in installed):
            continue
        manifest = UI / path / "package.json"
        if (installed.get(path, {}).get("version") != expected["version"] or not manifest.is_file()
                or json.loads(manifest.read_text(encoding="utf-8"))["version"] != expected["version"]):
            raise ValueError(f"Run npm ci in frontend. Dependency mismatch at {path}")
    if set(jobs).intersection((*BROWSERS, "offline", "paired", "midnight", "midnight-fixtures")):
        verify_chromium()


def command(job, output, repeats):
    python = sys.executable
    if job in {"backend", "recorder-backend", "runner"}:
        targets = []
        if job == "runner":
            targets = [SELF_TEST]
        if job == "recorder-backend":
            targets = [f"research_backend/tests/test_{name}.py" for name in RECORDER]
        return ROOT, [python, "-m", "pytest", "--ignore=tests/test_pg_integration.py", "-m", "not pg16", "-v", "-rs", "--tb=short", "--durations=15",
                      f"--junitxml={output / 'tests.xml'}", *targets]
    if job == "restart":
        return ROOT, [python, "scripts/verify_recording_engine.py"]
    if job == "paired":
        return ROOT, [python, "scripts/verify_paired_snapshot_restart.py"]
    if job == "midnight-fixtures":
        return ROOT, [python, "scripts/verify_saved_midnight_browser.py",
                      "--fixtures-only", "--out", str(output / "midnight")]
    if job == "midnight":
        return ROOT, [python, "scripts/verify_saved_midnight_browser.py",
                      "--data", os.environ[SOURCES[job]], "--out", str(output / "midnight")]
    if job in {"unit", "build"}:
        return UI, [shutil.which("npm.cmd") or "npm", "run", "test" if job == "unit" else "build"]
    if job not in (*BROWSERS, "offline"):
        raise ValueError(f"Unknown job {job}")
    args = ["node", "node_modules/@playwright/test/cli.js", "test", "--workers=1",
            "--retries=0", "--reporter=list,junit", "--output", str(output / "playwright")]
    if job == "offline":
        args.append("quote-recording-offline.spec.ts")
    elif job != "default":
        args.extend(["--config", f"playwright.{job}.config.ts"])
    if job == "recording":
        args.append(f"--repeat-each={repeats}")
    return UI, args


def allocate_ports(count):
    # Reserve all pairs together so the OS cannot return the same port to two suites.
    sockets = []
    try:
        for _ in range(2 * count):
            sock = socket.socket()
            sockets.append(sock)
            sock.bind(("127.0.0.1", 0))
        ports = [str(sock.getsockname()[1]) for sock in sockets]
        return list(zip(ports[::2], ports[1::2]))
    finally:
        for sock in sockets:
            sock.close()


def environment(tmp, ports, job=None):
    # Each server, helper and Python child inherits a guard and its own disposable root.
    (tmp / "sitecustomize.py").write_text('import sys; sys.modules["MetaTrader5"] = None\n')
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRADEFORGE_")}
    if job in SOURCES:
        key = SOURCES[job]
        env[key] = str(Path(os.environ[key]).resolve(strict=True))
    for key in ("PYTEST_ADDOPTS", "PYTHONOPTIMIZE", "PWDEBUG", "PLAYWRIGHT_HTML_OPEN",
                "PLAYWRIGHT_JUNIT_OUTPUT_FILE", "PLAYWRIGHT_JUNIT_OUTPUT_NAME",
                "PLAYWRIGHT_JUNIT_OUTPUT_DIR", "PLAYWRIGHT_JUNIT_INCLUDE_PROJECT_IN_TEST_NAME"):
        env.pop(key, None)
    env.update(PYTHONUNBUFFERED="1", TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp),
               PYTHONPATH=os.pathsep.join((str(tmp), str(ROOT))), PYTHONNOUSERSITE="1",
               TRADEFORGE_E2E_PYTHON=sys.executable, TRADEFORGE_STORAGE=str(tmp / "offline"),
               TRADEFORGE_DATA_DIR=str(tmp / "offline/research"),
               TRADEFORGE_E2E_API_PORT=ports[0], TRADEFORGE_E2E_UI_PORT=ports[1])
    return env


def test_counts(xml, fixtures=False):
    cases = ET.parse(xml).findall(".//testcase")
    if not cases:
        raise ValueError("No tests reported")
    skipped = [s.get("message", "") for case in cases for s in case.iter("skipped")]
    unexpected = []
    for case in cases:
        for skip in case.iter("skipped"):
            message = skip.get("message", "")
            if os.name == "nt" and message == "POSIX FIFO fixture":
                continue
            if (fixtures and case.get("classname", "").split(".")[-1] == "test_t10_numerical_acceptance"
                    and message == "Set TRADEFORGE_T10_SOURCE_STORAGE to the original pinned archive storage root"):
                continue
            unexpected.append(message)
    return len(cases), skipped, unexpected



# Opt-in Playwright reporter. No headers, page data, paths outside the
# repository, screenshots or exception text are included in this manifest.
TRIAL_REPORTER = r"""
const fs = require('node:fs')
const path = require('node:path')
module.exports = class TrialReporter {
  onBegin(config, suite) {
    this.id = t => JSON.stringify([t.parent.project().name,
      path.relative(config.rootDir, t.location.file).split(path.sep).join('/'),
      t.titlePath().slice(2), t.repeatEachIndex])
    this.collected = suite.allTests().map(this.id)
    this.passed = []
  }
  onTestEnd(test, result) {
    if (result.status === 'passed' && result.retry === 0) this.passed.push(this.id(test))
  }
  onEnd(result) {
    fs.writeFileSync(process.env.TF_BROWSER_RECEIPT, JSON.stringify({
      status:result.status, collected:this.collected, passed:this.passed
    }))
  }
}
"""


def trial_reporter(args, directory, env, shard):
    reporter = directory / "identity.cjs"
    reporter.write_text(TRIAL_REPORTER, encoding="utf8")
    args[args.index("--reporter=list,junit")] += f",{reporter}"
    if shard:
        args.append(f"--shard={shard}/3")
    env["TF_BROWSER_RECEIPT"] = str(directory / "browser.json")


def execute(job, evidence, ports, repeats, receipt=None, fixtures=False, *, private_only=False, browser_shard=None):
    start = monotonic()
    output = evidence / job
    output.mkdir()
    result = dict(job=job, started=datetime.now(UTC).isoformat(), ports=ports, status="BLOCKED")
    print(f"START   {job}", flush=True)
    try:
        if job in SOURCES and not fixtures:
            result["source"] = inspect_source(job, receipt)
        cwd, args = command(job, output, repeats)
        windows_backend = fixtures and os.name == "nt" and job == "backend"
        if windows_backend:
            args.extend(["-p", "scripts.market_collection"])
        if private_only and job=="backend":
            args.append("research_backend/tests/test_t10_numerical_acceptance.py")
        if private_only and job=="midnight":
            args.append("--historical-only")
        result.update(argv=args, cwd=str(cwd))
        with tempfile.TemporaryDirectory(prefix="tf-check-") as scratch, (output / "run.log").open("wb") as log:
            env = environment(Path(scratch), ports, None if fixtures else job)
            if windows_backend:
                env.update(SUITE="windows-public", TF_COLLECTION=str(output / "collection.json"))
            if private_only:
                env["TRADEFORGE_PRIVATE_EVIDENCE"]=str(output)
            if job in (*BROWSERS, "offline"):
                env["PLAYWRIGHT_JUNIT_OUTPUT_FILE"] = str(output / "tests.xml")
                if fixtures and os.environ.get("TF_WINDOWS_TRIAL") == "true":
                    trial_reporter(args, output, env, browser_shard)
            subprocess.run([sys.executable, "-c",
                            "import sys; assert 'MetaTrader5' in sys.modules and sys.modules['MetaTrader5'] is None"],
                           cwd=ROOT, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
            code = subprocess.run(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
            if not code and private_only and job=="midnight":
                manual=[sys.executable,"scripts/verify_midnight_manual.py","--repo",str(ROOT),
                        "--data",env[SOURCES[job]],"--out",str(output/"operator"),"--mode","after"]
                result["operator_argv"]=manual
                code=subprocess.run(manual,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
            result.update(exit_code=code, status="FAIL" if code else "PASS")
            if not code and job in (*BROWSERS, "offline", "backend", "runner", "recorder-backend"):
                count, skipped, unexpected = test_counts(output / "tests.xml", fixtures and job == "backend")
                result.update(tests=count, skipped=skipped)
                if private_only and job=="backend" and (count!=2 or skipped):
                    result.update(status="FAIL",reason="Both original T10 cases required")
                if unexpected:
                    result.update(status="BLOCKED", reason="Unexpected skipped tests")
    except (OSError, ValueError, subprocess.CalledProcessError, ET.ParseError) as exc:
        result.update(status="BLOCKED" if result["status"] != "FAIL" else "FAIL", reason=str(exc))
    result["seconds"] = round(monotonic() - start, 2)
    print(f"{result['status']:7} {job} {result['seconds']}s {result.get('reason', '')}", flush=True)
    return result


def verdict(results):
    states = {row["status"] for row in results}
    return "FAIL" if "FAIL" in states else "BLOCKED" if "BLOCKED" in states else "PASS"


def checkpoint(path, report):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Previously verified ancestor commit")
    mode_flags = parser.add_mutually_exclusive_group()
    mode_flags.add_argument("--full", action="store_true", help="Full suite including approved private archives")
    mode_flags.add_argument("--linux", action="store_true", help="Linux repository fixtures without private archives")
    mode_flags.add_argument("--windows-public", action="store_true", help="Windows repository fixtures without private archives or MT5")
    parser.add_argument("--plan", action="store_true", help="Only print changes and selected jobs")
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--recorder-runs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--out", type=Path, help="New evidence directory outside the worktree")
    args = parser.parse_args()
    if args.linux and not sys.platform.startswith("linux"):
        parser.error("--linux requires Linux")
    if args.windows_public and os.name != "nt":
        parser.error("--windows-public requires Windows")
    fixtures = args.linux or args.windows_public
    if not args.base and not args.full and not fixtures:
        parser.error("Supply --base, --linux, --windows-public or --full")
    start = monotonic()
    head = clean_head()
    base, paths = changes(args.base, head) if args.base else (None, [])
    if fixtures:
        mode = "windows-public" if args.windows_public else "linux-fixtures"
        jobs = REPOSITORY_JOBS
    else:
        mode, jobs = select(paths, args.full)
    report = dict(head=head, base=base, changed=paths, mode=mode, jobs=jobs,
                  workers=args.jobs, recorder_runs=args.recorder_runs, python=sys.version,
                  locks={})
    def lock_hashes():
        return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in LOCKS}

    if args.plan:
        report["locks"] = lock_hashes()
    if fixtures:
        report["not_assessed"] = ["T10 numerical archives", "paired source restart", "original Midnight history"]
    if args.windows_public:
        report["required_on_linux_backend"] = list(LINUX_WORKERS)
    print(json.dumps(report, indent=2))
    if args.plan:
        return 0
    if args.out:
        out = args.out.resolve()
        if out.is_relative_to(ROOT):
            raise ValueError("Keep evidence outside the worktree")
        for job, key in SOURCES.items():
            if job in jobs and os.environ.get(key) and out.is_relative_to(Path(os.environ[key]).resolve()):
                raise ValueError("Keep writable evidence outside verification inputs")
        out.mkdir(parents=True, exist_ok=False)
    else:
        out = Path(tempfile.mkdtemp(prefix="tf-evidence-"))
    print(f"Evidence {out}", flush=True)
    report.update(status="INCOMPLETE", results=[])
    summary = out / "report.json"
    checkpoint(summary, report)
    try:
        if base:
            with (out / "diff-check.log").open("wb") as log:
                diff = subprocess.run(["git", "diff", "--check", base, head], cwd=ROOT,
                                      stdout=log, stderr=subprocess.STDOUT)
            report["results"].append(dict(job="diff-check", exit_code=diff.returncode,
                                          status="FAIL" if diff.returncode else "PASS"))
        receipts = {} if fixtures else preflight(jobs, out)
        report["source_preflight"] = receipts
        report["locks"] = lock_hashes()
        checkpoint(summary, report)
        dependencies(jobs, without_mt5=args.windows_public)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(execute, job, out, ports, args.recorder_runs, receipts.get(job), fixtures)
                       for job, ports in zip(jobs, allocate_ports(len(jobs)))]
            for future in as_completed(futures):
                report["results"].append(future.result())
                report["seconds"] = round(monotonic() - start, 2)
                checkpoint(summary, report)
        report["source_final"] = {}
        for job, receipt in receipts.items():
            report["source_final"][job] = inspect_source(job, receipt)
        if clean_head() != head:
            raise ValueError("HEAD moved during verification")
        report["status"] = verdict(report["results"])
    except (OSError, ValueError, ImportError, subprocess.CalledProcessError) as exc:
        report.update(status="FAIL" if verdict(report["results"]) == "FAIL" else "BLOCKED", reason=str(exc))
        print(exc, file=sys.stderr)
    report["seconds"] = round(monotonic() - start, 2)
    checkpoint(summary, report)
    print(f"{mode} {report['status']} in {report['seconds']}s. Report {summary}")
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["status"]]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"BLOCKED {exc}", file=sys.stderr)
        sys.exit(2)
