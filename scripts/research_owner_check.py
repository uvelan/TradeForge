"""Verify the source inventory only. No application import, live discovery or owner transfer."""

import ast
import csv
import hashlib
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = "research_backend/app/"
PINS = {
    "docs/independence/workers.csv": "9c76c51e27ab1fc379f8c24b967d3b61ef427f5543e48431c506459a15d0188e",
    "docs/independence/schedules.csv": "39f1f2c3c1a470ddcf18a092362f7d67660b3e7c63afa1950c4bfc1978b5ab6c",
    "docs/runtime-owners.json": "1e7732957c9431a4cb813dacaf2cc2e9ba9668ba3661da0f8183aeb3629b677a",
}
LAUNCH = frozenset(
    "create_task ensure_future call_later call_at spawn Thread Timer Process Popen add_task "
    "create_subprocess_exec create_subprocess_shell start_soon run_coroutine_threadsafe run_in_executor "
    "ThreadPoolExecutor ProcessPoolExecutor".split()
)


def _read(root, path, expected=None):
    source = root / path
    if source.resolve(strict=True) != source or not source.is_file():
        raise ValueError(f"Unexpected owner source {path}")
    raw = source.read_bytes().replace(b"\r\n", b"\n")
    if expected is not None and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"Review owner or disablement drift in {path}")
    return raw.decode("utf-8-sig")


def manual(tree):
    """Compare ordered assignments, including arguments, without collapsing duplicate handles."""
    functions = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "manual_workers"]
    if len(functions) != 1:
        raise ValueError("Missing or duplicate manual context")
    body = functions[0]
    assignments = [n for n in ast.walk(body) if isinstance(n, ast.Assign)]
    bindings = [n for n in assignments if any(ast.unparse(t) == "start" for t in n.targets)]
    if len(bindings) != 1 or ast.unparse(bindings[0].value) != "workers.start":
        raise ValueError("Unbound manual launcher")
    calls = [c for c in ast.walk(body) if isinstance(c, ast.Call) and ast.unparse(c.func) in ("start", "workers.start")]
    records = []
    for node in sorted(assignments, key=lambda n: n.lineno):
        call = node.value
        if call not in calls:
            continue
        if (
            len(node.targets) != 1
            or not isinstance(node.targets[0], ast.Name)
            or ast.unparse(call.func) != "start"
            or len(call.args) != 1
            or call.keywords
            or not isinstance(call.args[0], ast.Call)
        ):
            raise ValueError("Ambiguous manual registration")
        records.append((node.targets[0].id, ast.unparse(call.args[0])))
    if len(records) != len(calls) or len(records) != 20 or len(dict(records)) != 20:
        raise ValueError("Unexpected manual registration count")
    return records


def schedules(tree):
    def values(name, kind):
        nodes = [
            n.value for n in tree.body if isinstance(n, ast.Assign) and any(ast.unparse(t) == name for t in n.targets)
        ]
        if len(nodes) != 1 or not isinstance(nodes[0], kind):
            raise ValueError(f"Expected literal {name}")
        return [ast.literal_eval(e) for e in (nodes[0].keys if kind is ast.Dict else nodes[0].elts)]

    jobs = values("JOBS", ast.Dict)
    interactive = values("INTERACTIVE", ast.Set)
    if (
        len(jobs) != 8
        or len(set(jobs)) != 8
        or len(interactive) != 3
        or set(interactive) != {"RECORD", "RECOVERY", "PAPER_START"}
    ):
        raise ValueError("Unexpected scheduler keys or interactive policy")
    return [(job, venue, "Interactive only" if job in interactive else "Transfer eligible") for job, venue in jobs]


def launches(tree):
    aliases = {
        a.asname: a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        for a in n.names
        if a.asname and a.name in LAUNCH
    }
    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            if aliases.get(name, name.rsplit(".", 1)[-1]) in LAUNCH or name == "asyncio.Task":
                sites.append(ast.unparse(node))
    return sorted(sites)


def check(root=ROOT):
    root = root.resolve(strict=True)
    workers, jobs, register = (_read(root, path, pin) for path, pin in PINS.items())
    owners = json.loads(register)["sources"]
    worker_rows = list(csv.DictReader(io.StringIO(workers)))
    job_rows = list(csv.DictReader(io.StringIO(jobs)))
    for path, item in owners.items():
        _read(root, path, item["sha256"])

    actual = manual(ast.parse(_read(root, APP + "main.py")))
    if actual != [(r["Manual handle"], r["Current target"]) for r in worker_rows]:
        raise ValueError("Manual target drift")
    planned = schedules(ast.parse(_read(root, APP + "job_ownership.py")))
    if planned != [(r["Job"], r["Venue"], r["Eligibility"]) for r in job_rows]:
        raise ValueError("Scheduled identity or eligibility drift")

    # Also inspect newly added files. Known queue consumers and opt-in foreground
    # entry points with no spawn primitive are pinned independently in the register.
    sites = {}
    for folder in (APP, "tradeforge", "scripts"):
        for source in sorted((root / folder).rglob("*.py")):
            path = source.relative_to(root).as_posix()
            calls = launches(ast.parse(_read(root, path), filename=path))
            if calls:
                if path not in owners:
                    raise ValueError(f"Unclassified launch in {path}")
                sites[path] = calls
    for source in (*root.glob("*.ps1"), *(root / "scripts").rglob("*.ps1")):
        if source.relative_to(root).as_posix() not in owners:
            raise ValueError("Unclassified PowerShell launcher")
    return dict(
        manual={r["Manual handle"]: r["Proposed owner profile"] for r in worker_rows},
        schedules={f"{job}/{venue}": status for job, venue, status in planned},
        owners={name: entry["classification"] for name, entry in owners.items()},
        launch_sites=sites,
        host_verified=False,
        transfer_authorized=False,
    )


if __name__ == "__main__":
    print(json.dumps(check(), sort_keys=True))
