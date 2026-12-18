"""Opt-in foreground watchdog. UI clients may disconnect without ending supervision."""
import argparse
import http.client
import json
import os
import socket
import struct
import subprocess
import sys
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

from tradeforge import service_health as health, supervisor_lock as lock

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
STARTUP_SECONDS = 120  # includes bounded PostgreSQL wake and migrations
CHECK_SECONDS = 2
STOP_SECONDS = 15
LEASE = struct.Struct("!d")
JOBS_EXPECTED = False  # Set by builds with a managed venue scheduler.


def profile() -> Path:
    storage = Path(os.environ.get("TRADEFORGE_STORAGE", ROOT / "storage")).resolve()
    data = Path(os.environ.get("TRADEFORGE_DATA_DIR", storage / "research")).resolve()
    if data != storage / "research":
        raise RuntimeError("Supervision requires the standard research directory under storage")
    return storage


def healthy(port, generation):
    """Bypass system proxies and redirects. Only acknowledge the child we spawned."""
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        conn.request("GET", "/api/health", headers={"Connection": "close"})
        response = conn.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(4096))
        return (isinstance(data, dict) and data.get("status") == "ready"
                and data.get("mode") == "observation" and data.get("generation") == generation)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _channel(server):
    """Only the parent holds the other end. EOF covers pause, stop and parent loss."""
    try:
        while len(signal := os.read(sys.stdin.fileno(), LEASE.size)) == LEASE.size:
            lock.acknowledge(LEASE.unpack(signal)[0])
    finally:
        lock.acknowledge(0.0)
        server.should_exit = True


def child(root, generation, revision):
    with lock.exclusive(root, "child"):
        return _serve(root, generation, revision)


def _serve(root, generation, revision):
    lock.arm(generation, revision)
    sys.modules["MetaTrader5"] = None
    desired = lock.read_intent(root)
    if desired.revision != revision or desired.state != "RUNNING":
        return 1
    with socket.socket() as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, desired.port))
            listener.listen()
        except OSError:
            return 2
        import uvicorn

        server = uvicorn.Server(uvicorn.Config(
            "tradeforge.api:app", host=HOST, port=desired.port, lifespan="on",
            access_log=False, log_level="warning", timeout_graceful_shutdown=5,
        ))
        Thread(target=_channel, args=(server,), daemon=True).start()
        lock.write_json(root, "listener.json", {"generation": generation})
        server.run(sockets=[listener])
        return 0


def spawn(root, generation, revision):
    env = dict(os.environ, TRADEFORGE_STORAGE=str(root),
               TRADEFORGE_DATA_DIR=str(root / "research"))
    return subprocess.Popen(
        [sys.executable, "-B", "-m", "scripts.supervisor", "_child", generation, revision],
        cwd=ROOT, env=env, stdin=subprocess.PIPE, bufsize=0,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


class Watchdog:
    def __init__(self, root, desired):
        self.root = root
        self.desired = desired
        self.generation = None
        self.transitions = []
        self.pending_incidents = []

    def running(self):
        return lock.read_intent(self.root) == self.desired

    def publish(self, state, reason, retry=None):
        now = datetime.now(UTC).isoformat()
        event = {"state": state, "reason": reason, "next_retry": retry,
                 "generation": self.generation}
        if not self.transitions or self.transitions[-1]["event"] != event:
            self.transitions = self.transitions[-19:] + [{"at": now, "event": event}]
            code = health.service_code(self.root, state, reason, self.generation)
            self.pending_incidents.append(health.service_event(state, code, now, retry))
            self.pending_incidents = self.pending_incidents[-health.HISTORY_LIMIT:]
        report = health.venues(self.root, self.generation)
        recorded = health.record(self.root, events=self.pending_incidents,
                                 metrics=health.host_metrics(self.root), venue_events=report["events"])
        if recorded:
            self.pending_incidents.clear()
        lock.write_json(self.root, "status.json", dict(
            event, heartbeat=now, revision=self.desired.revision, transitions=self.transitions, inbox_ok=recorded,
        ))

    def monitor(self, process):
        started = monotonic()
        ready_since = None
        misses = 0
        while self.running():
            code = process.poll()
            if code is not None:
                return ("loopback port unavailable" if code == 2 else "API exited"), ready_since
            try:
                bound = lock.read_json(self.root, "listener.json")
                owns_port = bound.get("generation") == self.generation
            except (OSError, RuntimeError, ValueError):
                owns_port = False
            ok = owns_port and healthy(self.desired.port, self.generation)
            if not self.running():
                break
            try:
                process.stdin.write(LEASE.pack(monotonic() + 10 if ok else 0))
            except OSError:
                return "API channel closed", ready_since
            if ok:
                ready_since = ready_since or monotonic()
                misses = 0
                self.publish("READY", "Both stores ready, local observation only")
            elif ready_since is not None:
                misses += 1
                if misses >= 3:
                    return "API health failed", ready_since
                self.publish("DEGRADED", "API health failed")
            elif monotonic() - started >= STARTUP_SECONDS:
                return "API startup timed out", None
            else:
                self.publish("WARMING", "Waiting for API and both stores")
            sleep(CHECK_SECONDS)
        return "Operator request", ready_since

    def run(self):
        failures = 0
        self.publish("STARTING", "Watchdog launched")
        while self.running():
            self.generation = uuid4().hex
            self.publish("RECONCILING", "Checking profile ownership")
            try:
                with lock.api_owner(self.root, self.root / "research"):
                    pass  # the API lifespan takes and holds its own locks
                process = spawn(self.root, self.generation, self.desired.revision)
            except (OSError, lock.Busy):
                reason, ready_since = "Profile busy or child launch failed", None
            else:
                try:
                    reason, ready_since = self.monitor(process)
                finally:
                    with suppress(OSError):  # The child may have exited before the last write.
                        process.stdin.close()
                    # Never signal a PID or replace an API while it may still own a store.
                    try:
                        process.wait(timeout=STOP_SECONDS)
                    except subprocess.TimeoutExpired:
                        self.publish("DEGRADED", "Shutdown timed out, check local API")
                        raise RuntimeError("API has not exited. Check owner before restarting") from None
            if not self.running():
                break
            if ready_since is not None and monotonic() - ready_since >= 60:
                failures = 0
            delay = min(60, 2 ** min(failures + 1, 6))
            failures += 1
            end = monotonic() + delay
            retry = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
            while self.running() and monotonic() < end:
                self.publish("DEGRADED", reason, retry)
                sleep(min(CHECK_SECONDS, max(0, end - monotonic())))
        self.publish("STOPPED", "Operator request")


def inactive(root, result):
    if (lock.occupied(root, "child") or lock.occupied(root, "api")
            or lock.occupied(root / "research", "api")):
        return dict(result, state="DEGRADED", reason="A profile owner is still present")
    return result


def status(root):
    desired = lock.read_intent(root)
    result = {"intent": desired.state, "port": desired.port, "state": "STOPPED",
              "reason": "No watchdog", "mode": "observation", "jobs": "disabled",
              "interactive": "MT5 requires an interactive session and is disabled"}
    if desired.state == "DISABLED" and not any(
        (base / ".runtime").exists() for base in (root, root / "research")
    ):
        return result
    if not lock.occupied(root, "watchdog"):
        if desired.state == "RUNNING":
            result.update(state="DEGRADED", reason="Watchdog absent, run watch to recover")
        return inactive(root, result)
    if desired.state != "RUNNING":
        return dict(result, state="STOPPING", reason="Operator request")
    try:
        latest = lock.read_json(root, "status.json")
        age = datetime.now(UTC) - datetime.fromisoformat(latest["heartbeat"])
        if latest["revision"] == desired.revision and 0 <= age.total_seconds() <= 10:
            result.update({key: latest[key] for key in (
                "state", "reason", "heartbeat", "generation", "next_retry")})
            result["inbox_ok"] = latest.get("inbox_ok") is not False
            report = health.venues(root, result["generation"])
            if JOBS_EXPECTED or report["stale"] or report["rows"]:
                result["jobs"] = health.job_status(result["state"], report)
            return result
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    return dict(result, state="DEGRADED", reason="No fresh watchdog heartbeat")


def control(root, action, port=None):
    if action == "status":
        return status(root)
    if action not in ("stop", "pause", "watch", "start", "resume"):
        raise ValueError("Unknown supervisor command")
    if action in ("stop", "pause"):
        with lock.exclusive(root, "command"):
            desired = lock.read_intent(root)
            state = "PAUSED" if action == "pause" else "STOPPED"
            if desired.state != state:
                lock.set_intent(root, state, desired.port)
                if not health.operator(root, state):
                    return dict(status(root), inbox_ok=False)
        return status(root)
    with lock.exclusive(root, "watchdog"):
        with lock.exclusive(root, "command"):
            previous = lock.read_intent(root)
            if action == "watch" and previous.state != "RUNNING":
                return inactive(root, {"intent": previous.state, "state": "STOPPED"})
            if previous.state in ("PAUSED", "STOPPED") and action != "resume":
                raise RuntimeError("Profile paused or stopped. Use resume explicitly")
            if action == "resume" and previous.state == "DISABLED":
                raise RuntimeError("Use start to opt in")
            desired = lock.set_intent(root, "RUNNING", previous.port if port is None else port)
            if not health.operator(root, "RUNNING"):
                print("Run requested. Incident inbox unavailable.", file=sys.stderr)
        Watchdog(root, desired).run()
    return status(root)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "_child":
        return child(profile(), *sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "watch", "pause", "resume", "stop", "status"))
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.port is not None and args.command not in ("start", "resume"):
        parser.error("--port only applies to start or resume")
    try:
        print(json.dumps(control(profile(), args.command, args.port)))
    except (RuntimeError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
    except OSError:
        parser.exit(1, "Check profile access and disk space\n")
    except KeyboardInterrupt:
        parser.exit(130, "Watchdog interrupted. Use stop to disable recovery\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
