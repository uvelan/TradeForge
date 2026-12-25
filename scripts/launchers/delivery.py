"""Local delivery ledger. Run python -m scripts.delivery --help in the original checkout."""
import argparse
import csv
import hashlib
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
DATABASE = ROOT / ".tradeforge-local" / "orchestration" / "state.sqlite3"
INPUTS = ("MULTI_MARKET_BACKLOG.csv", "MULTI_MARKET_IMPLEMENTATION_PLAN.md",
          "LEARNING_JOURNAL_IMPLEMENTATION.md")
STEPS = ("planned", "active", "implemented", "review", "merged", "verified")
EXCEPTIONS = ("blocked", "failed")
FIELDS = ("owner", "branch", "model", "next", "blocker", "tests", "review",
          "head", "pr", "merge", "ci", "worktree", "files", "evidence", "decision")


def utc():
    return datetime.now(UTC).isoformat(timespec="seconds")


def revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
    return dict(sha=git("rev-parse", "HEAD"), branch=git("branch", "--show-current") or "detached")


def hashes(folder):
    return {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in INPUTS}


def catalog(path):
    tasks = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = row["ID"]
            deps = row["Depends on"].split()
            if (not re.fullmatch(r"(P\d+|J)-\d+", key) or key in tasks
                    or len(set(deps)) != len(deps) or row["Status"] not in ("Planned", "Gated")):
                raise ValueError(f"Invalid backlog entry {key}")
            tasks[key] = dict(id=key, title=row["Work item"], acceptance=row["Acceptance evidence"],
                              needs=deps, status=row["Status"].lower())
    if not tasks:
        raise ValueError("Empty backlog")
    remaining = set(tasks)
    while remaining:
        roots = {k for k in remaining if all(d in tasks and d not in remaining for d in tasks[k]["needs"])}
        if not roots:
            raise ValueError("Missing or cyclic dependencies " + ", ".join(sorted(remaining)))
        remaining -= roots
    return tasks


def ready(tasks, task):
    return all(tasks[d]["status"] == "verified" for d in task["needs"])


def transition(tasks, key, new, changes):
    if key not in tasks:
        raise ValueError("Unknown task")
    task = tasks[key]
    old = task["status"]
    if old == "gated" or new == "gated":
        raise ValueError("Broker scope is gated")
    if new not in STEPS + EXCEPTIONS or set(changes) - set(FIELDS):
        raise ValueError("Unknown state or field")
    if old == "verified":
        raise ValueError("Open a follow-up for verified work")
    allowed = set(EXCEPTIONS) | {old, "active"}
    if old in STEPS:
        allowed.add(STEPS[STEPS.index(old) + 1])
    if new not in allowed:
        raise ValueError("Advance one stage at a time or return to active for rework")
    if new not in EXCEPTIONS and not ready(tasks, task):
        raise ValueError("Dependencies must be verified first")
    if new == "active" and old != new:
        for field in ("tests", "review", "head", "pr", "merge", "ci", "evidence"):
            task.pop(field, None)
    if new not in EXCEPTIONS:
        task.pop("blocker", None)
    # A repeated checkpoint must not reuse receipts from a different revision.
    if old in ("implemented", "review", "merged") and new != "active" and (
            "head" in changes and changes["head"] != task["head"]):
        raise ValueError("Return to active and retest the changed head")
    if old == "merged" and new != "active" and any(
            field in changes and changes[field] != task[field] for field in ("merge", "pr")):
        raise ValueError("Reconcile the changed merge first")
    if new != "verified" and {"ci", "evidence"} & changes.keys():
        raise ValueError("Supply CI and acceptance evidence at the verified checkpoint")
    if new == "verified" and not {"ci", "evidence"} <= changes.keys():
        raise ValueError("Missing fresh --ci or --evidence")
    if new == "implemented" and old != new and not {"head", "tests"} <= changes.keys():
        raise ValueError("Missing fresh --head or --tests")
    if new == "merged" and old != new and not {"merge", "pr", "review"} <= changes.keys():
        raise ValueError("Missing fresh --merge, --pr or --review")
    task.update(changes)
    required = ["blocker"] if new in EXCEPTIONS else []
    if new not in EXCEPTIONS and new != "planned":
        required.extend(["owner", "branch"])
        if new != "verified":
            required.append("next")
        if STEPS.index(new) >= STEPS.index("implemented"):
            required.extend(["head", "tests"])
        if new in ("merged", "verified"):
            required.extend(["review", "pr", "merge"])
        if new == "verified":
            required.extend(["ci", "evidence"])
    for field in required:
        if not task.get(field, "").strip():
            raise ValueError("Missing --" + field)
    for field in ("head", "merge"):
        if field in task and not re.fullmatch("[a-f0-9]{40}", task[field]):
            raise ValueError("Provide a full SHA for --" + field)
    if "pr" in task and not re.fullmatch("[1-9][0-9]*", task["pr"]):
        raise ValueError("Use a numeric PR")
    task["status"] = new


class Ledger:
    def __init__(self, db=DATABASE, docs=ROOT / "docs"):
        self.db, self.docs = db, docs

    def read(self):
        if not self.db.is_file():
            raise ValueError("Run init first")
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("BEGIN")
            row = conn.execute("SELECT payload FROM checkpoints ORDER BY rev DESC LIMIT 1").fetchone()
            if not row:
                raise ValueError("Empty ledger")
            state = json.loads(row[0])
            state["history"] = [dict(revision=r, at=a, task=t, status=s) for r, a, t, s in conn.execute(
                "SELECT rev,at,task,status FROM checkpoints ORDER BY rev DESC LIMIT 100")]
        state["drift"] = state["sources"] != hashes(self.docs)
        return state

    def write(self, key=None, expected=None, status=None, changes=None):
        if key is None:
            self.db.parent.mkdir(parents=True, exist_ok=True)
        elif not self.db.exists():
            raise ValueError("Run init first")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS checkpoints (
                rev INTEGER PRIMARY KEY, at TEXT, task TEXT, status TEXT, payload TEXT NOT NULL)""")
            row = conn.execute("SELECT rev,payload FROM checkpoints ORDER BY rev DESC LIMIT 1").fetchone()
            if row and key is None:
                return
            sources = hashes(self.docs)
            now = utc()
            if key is None:
                state = dict(revision=1, scope="Paper roadmap and Journal", sources=sources,
                             baseline=revision(), tasks=catalog(self.docs / INPUTS[0]))
                status = "initialized"
            else:
                if not row or row[0] != expected:
                    raise ValueError("Stale checkpoint. Run resume before retrying.")
                state = json.loads(row[1])
                if state["sources"] != sources:
                    raise ValueError("Plan inputs changed. Reconcile before updating.")
                transition(state["tasks"], key, status, changes)
                state["tasks"][key]["updated"] = now
                state["revision"] += 1
            state["at"] = now
            if hashes(self.docs) != sources:
                raise ValueError("Inputs changed during checkpoint")
            conn.execute("INSERT INTO checkpoints VALUES(?,?,?,?,?)",
                         (state["revision"], now, key, status, json.dumps(state)))


def snapshot(ledger):
    state = ledger.read()
    tasks = state["tasks"]
    for t in tasks.values():
        # Only expose the operator-facing projection. Private commands, logs and paths stay local.
        for field in ("worktree", "files", "next", "decision"):
            t.pop(field, None)
        if t["status"] == "planned" and ready(tasks, t):
            t["status"] = "ready"
    state["checkout"] = revision()
    state.pop("sources")
    return state


ASSETS = {
    "/": ("docs/progress/index.html", "text/html; charset=utf-8"),
    "/styles.css": ("docs/progress/styles.css", "text/css"),
    "/dashboard.js": ("docs/progress/dashboard.js", "text/javascript"),
    "/type.woff2": ("frontend/node_modules/@fontsource-variable/dm-sans/files/dm-sans-latin-wght-normal.woff2",
                     "font/woff2"),
}


def handler(ledger):
    class Progress(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            path = urlsplit(self.path).path
            try:
                if path == "/status.json":
                    data = json.dumps(snapshot(ledger)).encode()
                    mime = "application/json"
                elif path in ASSETS:
                    source, mime = ASSETS[path]
                    data = (ROOT / source).read_bytes()
                else:
                    return self.send_error(404)
            except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error):
                return self.send_error(503)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    return Progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("init", help="Initialize once from the local plans")
    actions.add_parser("resume", help="Read the latest checkpoint and show eligible work")
    update = actions.add_parser("checkpoint", help="Record a single task transition")
    update.add_argument("task")
    update.add_argument("status", choices=STEPS[1:] + EXCEPTIONS)
    update.add_argument("--revision", required=True, type=int)
    for field in FIELDS:
        update.add_argument("--" + field)
    server = actions.add_parser("serve", help="Run the loopback dashboard")
    server.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()
    ledger = Ledger()
    if args.action == "init":
        ledger.write()
    if args.action == "checkpoint":
        ledger.write(args.task, args.revision, args.status,
                     {f: getattr(args, f) for f in FIELDS if getattr(args, f) is not None})
    state = ledger.read()
    if args.action == "serve":
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler(ledger)) as http:
            print(f"http://127.0.0.1:{http.server_port}/", flush=True)
            http.serve_forever()
        return
    current = revision()
    print(f"Checkpoint {state['revision']} at {state['at']} | {state['scope']}")
    print("Base", state["baseline"]["sha"], "local", current["sha"])
    if state["drift"]:
        print("Inputs changed. Reconcile the plan before continuing.")
    if current != state["baseline"]:
        print("Checkout changed. Recheck Git, reviews and CI before resuming.")
    for task in state["tasks"].values():
        if task["status"] == "planned" and not ready(state["tasks"], task):
            continue
        if task["status"] not in ("verified", "gated"):
            print(task["id"], task["status"], task["title"], task.get("owner", ""),
                  task.get("blocker") or task.get("next") or task["acceptance"])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, sqlite3.Error, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
