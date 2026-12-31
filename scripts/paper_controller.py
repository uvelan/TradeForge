"""Versioned, opt-in synthetic India controller. Never attaches to a running desk."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from scripts import paper_engine as engine
from scripts.paper_watchdog import Watchdog, admission_lock, approved, current
from tradeforge.supervisor_lock import Busy, exclusive, occupied, read_json, write_json

ROOT = Path(__file__).resolve().parents[1]
JOURNAL = "simulation.sqlite"
META = ("schema", "campaign", "revision", "origin", "source", "enabled", "paper_only", "order_authority")


def now():
    return time.time_ns() // 1_000_000


def encode(item):
    return json.dumps(item, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(item):
    return hashlib.sha256(encode(item)).hexdigest()


def attest(revision):
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, timeout=10, stderr=subprocess.DEVNULL
        ).decode().strip()

    if (not __debug__ or Path.cwd().resolve() != ROOT or git("rev-parse", "HEAD") != revision
            or git("status", "--porcelain")):
        raise ValueError("A clean checkout of the expected revision with ordinary Python is required")


def halted(profile):
    # Opt-in fixture profiles have no links to the private runner or its paths.
    return any((folder / "HALT").exists() for folder in (
        profile, profile.parent, profile.parent.parent, profile / ".runtime", ROOT
    ))


def init(profile, revision):
    attest(revision)
    profile = profile.resolve()
    if profile.is_relative_to(ROOT) or halted(profile):
        raise ValueError("Use a new external, non-halted fixture profile")
    profile.mkdir(exist_ok=False)
    (profile / ".runtime").mkdir()
    manifest = dict(
        schema=1, campaign=uuid4().hex, origin=now(), revision=revision, profile=str(profile),
        **asdict(engine.BINDING),
    )
    pin = digest(manifest)
    write_json(profile, "manifest", manifest)
    with closing(sqlite3.connect(profile / JOURNAL)) as db, db:
        db.execute("CREATE TABLE identity(pin TEXT PRIMARY KEY, epoch TEXT, pid INTEGER)")
        db.execute("INSERT INTO identity VALUES(?, '', 0)", (pin,))
        # Each event is the pulse and its full checkpoint in one atomic record.
        db.execute("CREATE TABLE pulses(seq INTEGER PRIMARY KEY, at INTEGER, sha TEXT, payload BLOB)")
        db.execute("CREATE UNIQUE INDEX pulse_time ON pulses(at)")
        state = {k: manifest[k] for k in META}
        state.update(seq=0, at=manifest["origin"], phase="READY", epoch="", worker_pid=0,
                     books=engine.initial(), venues={})
        db.execute("INSERT INTO pulses VALUES(0, ?, ?, ?)", (state["at"], digest(state), encode(state)))
    with closing(sqlite3.connect(profile / "writer.sqlite3")) as lease:
        lease.execute("PRAGMA user_version=1")
    write_json(profile, "witness", witness(state))
    write_json(profile, "established", {"pin": pin, "origin": manifest["origin"]})
    return pin


def config(profile, pin):
    record = read_json(profile, "manifest")
    if (digest(record) != pin or record["profile"] != str(profile.resolve())
            or any(record.get(k) != v for k, v in asdict(engine.BINDING).items())
            or read_json(profile, "established") != {"pin": pin, "origin": record["origin"]}):
        raise ValueError("Paper profile identity mismatch")
    return record


def connect(profile, *, write=False):
    mode = "rw" if write else "ro"
    db = sqlite3.connect((profile / JOURNAL).resolve().as_uri() + "?mode=" + mode, uri=True, timeout=0)
    if write:
        db.execute("PRAGMA synchronous=FULL")
    return db


def witness(state):
    return dict(seq=state["seq"], at=state["at"], sha=digest(state))


def decode(row, manifest):
    seq, stamp, sha, payload = row
    state = json.loads(payload)
    if (digest(state) != sha or (state["seq"], state["at"]) != (seq, stamp)
            or any(state[k] != manifest[k] for k in META)):
        raise ValueError("Invalid paper pulse")
    engine.validate(state["books"])
    return state


def snapshot(db, profile, pin, *, recover=False):
    manifest = config(profile, pin)
    marker = read_json(profile, "witness")
    [(saved, epoch, pid)] = db.execute("SELECT * FROM identity").fetchall()
    row = db.execute("SELECT * FROM pulses ORDER BY seq DESC LIMIT 1").fetchone()
    if saved != pin or not row:
        raise ValueError("Missing or foreign ledger")
    state = decode(row, manifest)
    seq = state["seq"]
    if db.execute("SELECT count(*) FROM pulses").fetchone()[0] != seq + 1:
        raise ValueError("Missing paper pulse")
    if (epoch, pid) != (state["epoch"], state["worker_pid"]):
        raise ValueError("Owner evidence mismatch")
    if recover:
        total = 0
        last = manifest["origin"] - 1
        for index, event in enumerate(db.execute("SELECT * FROM pulses ORDER BY seq")):
            if event[0] != index or decode(event, manifest)["at"] <= last:
                raise ValueError("Discontinuous paper history")
            last, total = event[1], total + 1
        if total != seq + 1:
            raise ValueError("Invalid journal length")
    if marker != witness(state):
        # A process may have died after SQLite commit and before witness replace.
        previous = db.execute("SELECT * FROM pulses WHERE seq=?", (seq - 1,)).fetchone()
        if not recover or not previous or marker != witness(decode(previous, manifest)):
            raise ValueError("Unverified witness")
        write_json(profile, "witness", witness(state))
    return state


def latest(profile, pin):
    with closing(connect(profile)) as db:
        db.execute("BEGIN")
        return snapshot(db, profile, pin)


def pulses(profile, pin, start_ms, end_ms, *, include_previous=False):
    """Read one consistent half-open slice. A missing checkpoint is not flat."""
    with closing(connect(profile)) as db:
        db.execute("BEGIN")
        snapshot(db, profile, pin)
        manifest = config(profile, pin)
        prior = (db.execute("SELECT * FROM pulses WHERE at<? ORDER BY at DESC LIMIT 1",
                            (start_ms,)).fetchone() if include_previous else None)
        rows = db.execute("SELECT * FROM pulses WHERE seq>0 AND at>=? AND at<? ORDER BY at",
                          (start_ms, end_ms))
        selected = [decode(prior, manifest)] if prior else []
        return selected + [decode(row, manifest) for row in rows]


def health(profile):
    try:
        return read_json(profile, "health")
    except (OSError, ValueError):
        return {}


def supervisor_present(profile, receipt):
    # A new supervisor can hold the profile lock before it has adopted the
    # worker. An OK from the old generation cannot authorize this gap.
    generation = receipt.get("generation")
    return bool(
        isinstance(generation, str) and len(generation) == 32
        and all(ch in "0123456789abcdef" for ch in generation)
        and occupied(profile, "supervisor")
        and occupied(profile, "supervisor-" + generation)
    )


def status(profile, pin):
    state = latest(profile, pin)
    h, stamp, halt = health(profile), now(), halted(profile)
    recent = bool(
        current(h, state["epoch"], stamp, diagnostic=True)
        and current(state, state["epoch"], stamp, diagnostic=True)
        and h.get("worker_pid") == state["worker_pid"]
        and supervisor_present(profile, h) and occupied(profile, "worker")
    )
    return dict(state, supervisor_pid=h.get("supervisor_pid"), heartbeat_current=recent,
                healthy=(recent and state["phase"] == "SIMULATING" and not halt
                         and approved(h, state, stamp) and resources(profile)),
                health=h.get("health", "UNKNOWN"), halt=halt)

def _commit(db, profile, state):
    db.execute("INSERT INTO pulses VALUES(?,?,?,?)",
               (state["seq"], state["at"], digest(state), encode(state)))
    # Stop publishes independent intent before waiting for publication. A stop
    # observed while staging an admission rolls back this entire transaction.
    if state["phase"] == "SIMULATING" and halted(profile):
        raise Busy("Operator stop before commit")
    db.commit()
    write_json(profile, "witness", witness(state))


def claim(profile, pin, epoch):
    """Only the lifetime worker-lock holder may replace an epoch."""
    with exclusive(profile, "publication"), closing(connect(profile, write=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        state = snapshot(db, profile, pin, recover=True)
        if not epoch or state["epoch"] == epoch or state["phase"] == "STOPPED":
            raise ValueError("Invalid worker transition")
        if halted(profile) or not occupied(profile, "supervisor"):
            raise ValueError("Missing supervisor or halted")
        stamp = now()
        if stamp <= state["at"]:
            raise ValueError("Non-monotonic campaign clock")
        engine.reject_pending(state["books"], "RESTART")
        state.update(seq=state["seq"]+1, at=stamp, epoch=epoch, worker_pid=os.getpid(),
                     phase="STARTING", venues={})
        db.execute("UPDATE identity SET epoch=?, pid=?", (epoch, os.getpid()))
        _commit(db, profile, state)


def resources(profile):
    return shutil.disk_usage(profile).free >= 64 * 1024**2


def tick(profile, pin, epoch):
    with exclusive(profile, "publication"), closing(connect(profile, write=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        state = snapshot(db, profile, pin)
        if (state["epoch"], state["worker_pid"]) != (epoch, os.getpid()):
            raise ValueError("Stale paper writer")
        if state["phase"] == "STOPPED":
            return state
        stamp = now()
        if stamp <= state["at"]:
            raise ValueError("Non-monotonic campaign clock")

        def authorized():
            receipt = health(profile)
            return (not halted(profile) and resources(profile) and supervisor_present(profile, receipt)
                    and approved(receipt, state, now()))

        with admission_lock(profile) as lease:
            permit = lease and authorized()
            books, venues = engine.advance(state["books"], permit=permit)
            if permit and not authorized():
                permit = False
                books, venues = engine.advance(state["books"], permit=False)
            phase = "SIMULATING" if permit else "PROTECT_ONLY"
            if halted(profile) and engine.flat(books):
                phase = "STOPPED"
            state.update(seq=state["seq"]+1, at=stamp, books=books, venues=venues, phase=phase)
            _commit(db, profile, state)
            return state


def stop(profile, pin):
    config(profile, pin)
    # Persist even under prolonged publication contention. Never advertise
    # acknowledgment until an in-flight transaction has released its lock.
    with (profile / "HALT").open("ab") as f:
        f.write(b"HALT\n")
        f.flush()
        os.fsync(f.fileno())
    if os.name == "posix":
        directory = os.open(profile, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    try:
        with exclusive(profile, "publication"):
            return True
    except Busy:
        return False


def repair_witness(profile, pin):
    """Recover only an independently verifiable witness. Never launch or resume."""
    attest(config(profile, pin)["revision"])
    with (exclusive(profile, "launcher"), exclusive(profile, "supervisor"),
          exclusive(profile, "worker"), exclusive(profile, "publication"),
          closing(connect(profile)) as db):
        db.execute("BEGIN")
        state = snapshot(db, profile, pin, recover=True)
        flat = engine.flat(state["books"])
        return dict(phase=state["phase"], seq=state["seq"], halt=halted(profile),
                    flat=flat, manual_required=not flat,
                    action="RECONCILE_EXPOSURE" if not flat else "INSPECT_STATUS")


def _launch(profile, pin, role, *args):
    kwargs = (dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
              if os.name == "nt" else dict(start_new_session=True))
    return subprocess.Popen(
        [sys.executable, "-B", "-m", "scripts.paper_controller", role, str(profile), pin, *args],
        cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs,
    )


def worker(profile, pin, epoch):
    with exclusive(profile, "worker"):
        intent = read_json(profile, "intent")
        if (intent["epoch"] != epoch or not occupied(profile, "supervisor")
                or intent["pin"] != pin or intent["until"] < now()):
            raise ValueError("Unverified worker request")
        claim(profile, pin, epoch)
        write_json(profile, "owner", dict(epoch=epoch, pid=os.getpid(), pin=pin))
        while True:
            time.sleep(1)
            try:
                if tick(profile, pin, epoch)["phase"] == "STOPPED":
                    return
            except Busy:
                continue
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise


def verified_owner(profile, pin, state):
    # On Windows a venv launcher may proxy the interpreter. Bind the epoch to
    # the actual lock holder and its durable receipt, never to Popen.pid.
    return (occupied(profile, "worker")
            and read_json(profile, "owner") == dict(epoch=state["epoch"], pid=state["worker_pid"], pin=pin))


def supervise(profile, pin, launch_id=None):
    generation = uuid4().hex
    with exclusive(profile, "supervisor"), exclusive(profile, "supervisor-" + generation):
        if halted(profile):
            raise ValueError("HALT preserved")
        child = None
        if occupied(profile, "worker"):
            state = latest(profile, pin)
            epoch = state["epoch"]
            prior = health(profile)
            if (not verified_owner(profile, pin, state) or not current(state, epoch, now()) or prior.get("epoch") != epoch
                    or prior.get("worker_pid") != state["worker_pid"]
                    or not isinstance(prior.get("seq"), int) or state["seq"] < prior["seq"]):
                raise ValueError("Cannot verify the existing worker")
        else:
            epoch = uuid4().hex
            write_json(profile, "intent", dict(pin=pin, epoch=epoch, until=now()+30_000))
            child = _launch(profile, pin, "_worker", epoch)
        watch = Watchdog(epoch, os.getpid(), now)
        while True:
            last = watch.poll(
                lambda: latest(profile, pin),
                lambda row: write_json(profile, "health", dict(row, launch_id=launch_id, generation=generation)),
                owner=lambda s: verified_owner(profile, pin, s),
                resources=lambda: resources(profile),
            )
            if child is not None and child.poll() is not None:
                return child.returncode
            if child is None and not occupied(profile, "worker"):
                return 0 if halted(profile) else 1
            if last["health"] == "READ_FAULT":
                time.sleep(.5)
            else:
                time.sleep(.2)


def start(profile, pin):
    with exclusive(profile, "launcher"):
        if occupied(profile, "supervisor") or halted(profile):
            raise ValueError("Supervisor already running or HALT preserved")
        launch_id = uuid4().hex
        child = _launch(profile, pin, "serve", launch_id)
        deadline = time.monotonic() + 30
        while child.poll() is None and time.monotonic() < deadline:
            receipt = health(profile)
            if (receipt.get("launch_id") == launch_id and receipt.get("health") == "OK"
                    and occupied(profile, "supervisor") and occupied(profile, "worker")):
                return receipt["supervisor_pid"]
            time.sleep(.1)
        raise RuntimeError("Readiness unconfirmed; check status and owner before attempting recovery")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "start", "serve", "status", "stop", "repair-witness", "publish-window", "_worker"])
    parser.add_argument("profile", type=Path)
    parser.add_argument("pin", help="Expected clean Git revision for init, or the issued profile digest otherwise")
    parser.add_argument("epoch", nargs="?")
    parser.add_argument("--number", type=int, help="One-based completed window for publish-window")
    args = parser.parse_args()
    folder, pin = args.profile.resolve(), args.pin
    if args.action == "init":
        print(init(folder, pin))
    elif args.action == "status":
        print(json.dumps(status(folder, pin), allow_nan=False))
    elif args.action == "stop":
        if not stop(folder, pin):
            print("HALT persisted. Publication acknowledgment pending. Verify status and retry stop.")
            return 2
    elif args.action == "publish-window":
        from scripts.paper_reporting import publish_window
        print(json.dumps(publish_window(folder, pin, args.number), allow_nan=False))
    elif args.action == "repair-witness":
        result = repair_witness(folder, pin)
        print(json.dumps(result))
        return 2 if result["manual_required"] else 0
    else:
        attest(config(folder, pin)["revision"])
        if args.action == "start":
            print(start(folder, pin))
        elif args.action == "serve":
            return supervise(folder, pin, args.epoch)
        else:
            worker(folder, pin, args.epoch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
