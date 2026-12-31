"""Local diagnostics only. No database, provider, broker or network access."""
import ctypes
import errno
import os
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from . import supervisor_lock as lock

LOW_BYTES = 1024 ** 3
HISTORY_LIMIT = 160
VENUES = ("FX", "NSE", "BSE")
STATES = {"STARTING", "RECONCILING", "WARMING", "READY", "DEGRADED", "CLOSED", "STOPPED", "STOPPING"}
# Only these fixed texts can be displayed. Never forward exceptions, logs or provider content.
HELP = {
    "STARTING": ("Watchdog started", "Wait for store checks before relying on this session."),
    "RECONCILING": ("Checking ownership", "Allow the previous owner to finish shutting down."),
    "WARMING": ("Waiting for storage", "Allow up to two minutes for the local database to start."),
    "READY": ("Both stores ready", "Review venue status separately before relying on market coverage."),
    "RECOVERED": ("Service recovered", "Review the gap since the last failure. No missed trade is submitted."),
    "STOPPED": ("Service stopped", "Use start for a new profile or resume after an intentional stop."),
    "STOPPING": ("Stop requested", "Wait for the service to stop before starting another owner."),
    "PAUSED": ("Paused by operator", "Use resume when ready to continue."),
    "DISABLED": ("Supervision is off", "Use start-supervisor.ps1 start to opt in for this profile."),
    "RUNNING": ("Run requested", "Wait for the matching watchdog heartbeat."),
    "DATABASE_UNAVAILABLE": ("Database unavailable", "Check the local stores and WSL PostgreSQL if configured. Keep the original binding and wait for retry."),
    "STORAGE_BLOCKED": ("Profile access blocked", "Check directory permissions, store links and database bindings as the profile owner."),
    "LOW_DISK": ("Disk space low", "Free space on the profile volume. Keep the databases and recovery files intact."),
    "DISK_OK": ("Disk space restored", "Confirm storage checks pass before resuming work."),
    "LOGIN_REQUIRED": ("Sign-in required", "Sign in as the Windows profile owner. For an expired provider session, renew it in provider settings."),
    "SESSION_DISCONNECTED": ("Windows session unavailable", "Reconnect the interactive Windows session before using a desktop terminal. Managed MT5 remains disabled."),
    "SESSION_ACTIVE": ("Windows session active", "A Windows session alone does not confirm a provider login."),
    "NO_WATCHDOG": ("Watchdog absent", "Check for a remaining API owner, then run start-supervisor.ps1 watch."),
    "STALE_HEARTBEAT": ("Heartbeat missing or stale", "Check the watchdog window, system clock and free disk space."),
    "PORT_BUSY": ("Loopback port unavailable", "Check local listeners and choose an unused port. Leave unrelated processes running."),
    "OWNER_BUSY": ("Profile owner or startup conflict", "Check for another API or child process before retrying. Keep lock files in place."),
    "API_EXITED": ("API stopped unexpectedly", "Check startup requirements and the next retry. Keep the watchdog running."),
    "HEALTH_FAILED": ("API health check failed", "Check local service and database availability. Wait for a fresh heartbeat."),
    "INBOX_BLOCKED": ("Incident history unavailable", "Check profile storage and permissions. Current observations may be missing from history."),
    "VENUE_STALE": ("Venue report unavailable", "Check the venue scheduler heartbeat and active generation. Queue and feed ages are unknown."),
    "UNKNOWN": ("Unrecognized status", "Check the local supervisor and the installed application version."),
}
SERVICE_CODES = {
    "API exited": "API_EXITED", "API channel closed": "API_EXITED",
    "loopback port unavailable": "PORT_BUSY",
    "Profile busy or child launch failed": "OWNER_BUSY", "A profile owner is still present": "OWNER_BUSY",
    "Watchdog absent, run watch to recover": "NO_WATCHDOG",
    "No fresh watchdog heartbeat": "STALE_HEARTBEAT",
}
VENUE_CODES = set("""
SESSION_OPEN SESSION_CLOSED WEEKEND HOLIDAY BREAK OUTSIDE_SESSION UNKNOWN_CALENDAR
CALENDAR_CHANGED WAITING_FOR_OPEN CLOCK_UNCERTAIN CLOCK_SKEW RECONCILING WARMING READY
WAITING_FOR_DATA DATA_STALE NO_DATA PAUSED STOPPED LOGIN_REQUIRED LEASE_BUSY LEASE_EXPIRED
JOB_DUE JOB_STARTED JOB_COMPLETED JOB_FAILED JOB_SKIPPED JOB_MISSED CATCH_UP ALREADY_CLAIMED
NO_JOBS JOBS_DISABLED AWAITING_ACK OFFLINE_ONLY DATABASE_UNAVAILABLE STORAGE_BLOCKED LOW_DISK
""".split())
FAILURES = {"LOGIN_REQUIRED", "LOW_DISK", "DATABASE_UNAVAILABLE", "STORAGE_BLOCKED",
            "OWNER_BUSY", "HEALTH_FAILED"}
INVALID = (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError, RecursionError)


def now():
    return datetime.now(UTC)


def _time(value):
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("Missing timezone")
    return at.astimezone(UTC)


def startup_failure(root, generation, error, *, database=False):
    """Only relay a code tied to the child. A failed diagnostic must not mask the original error."""
    code = "DATABASE_UNAVAILABLE" if database else "HEALTH_FAILED"
    if isinstance(error, lock.Busy):
        code = "OWNER_BUSY"
    elif isinstance(error, PermissionError) or (isinstance(error, RuntimeError) and not database):
        code = "STORAGE_BLOCKED"
    elif isinstance(error, (sqlite3.Error, subprocess.SubprocessError, ConnectionError, OSError)) \
            or type(error).__module__.split(".")[0] in {"psycopg", "sqlalchemy"}:
        code = "DATABASE_UNAVAILABLE"
    if getattr(error, "errno", None) == errno.ENOSPC or getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
        code = "LOW_DISK"
    trace = error.__traceback__
    while trace:
        frame = trace.tb_frame
        if frame.f_globals.get("__name__") == "tradeforge.postgres" and frame.f_code.co_name == "protect":
            code = "LOGIN_REQUIRED"
        trace = trace.tb_next
    try:
        lock.write_json(root, "failure.json", dict(generation=generation, code=code, at=now().isoformat()))
    except INVALID:
        pass
    return code


def service_code(root, state, reason, generation):
    if state != "DEGRADED":
        return state if state in HELP else "UNKNOWN"
    if generation and reason in ("API exited", "API channel closed", "API health failed", "API startup timed out"):
        try:
            info = lock.read_json(root, "failure.json")
            if (info["generation"] == generation and info["code"] in FAILURES
                    and 0 <= (now() - _time(info["at"])).total_seconds() < 120):
                return info["code"]
        except INVALID:
            pass
    return SERVICE_CODES.get(reason, "HEALTH_FAILED") if isinstance(reason, str) else "UNKNOWN"


def _number(value):
    return value if type(value) is int and 0 <= value <= 2**53-1 else None


def _event(scope, state, code, at, next_retry=None):
    if (scope not in ("Service", "Operator", "Disk", "Windows", *VENUES)
            or state not in STATES or code not in HELP.keys() | VENUE_CODES):
        raise ValueError("Unexpected incident")
    return dict(scope=scope, state=state, code=code, at=_time(at).isoformat(),
                next_retry=_time(next_retry).isoformat() if next_retry is not None else None)


def _venue(row, at):
    if not isinstance(row, dict) or row.get("venue") not in VENUES:
        raise ValueError("Invalid venue")
    reason = row["reason"] if row["reason"] in VENUE_CODES else "UNKNOWN"
    return _event(row["venue"], row["state"], reason, at, row.get("next_retry"))


def venues(root, generation):
    """Missing or stale evidence never enables jobs or implies a healthy feed."""
    missing = dict(rows=[], events=[], managed_jobs=None, stale=True)
    if not generation:
        return missing
    try:
        data = lock.read_json(root, "venue-status.json")
        heartbeat = _time(data["heartbeat"])
        if (type(data["version"]) is not int or data["version"] != 1 or data["generation"] != generation
                or not 0 <= (now() - heartbeat).total_seconds() <= 60):
            return missing
        rows = [_venue(row, data["heartbeat"]) | {
            k: _number(row.get(k)) for k in ("queue_depth", "lag_ms", "data_age_ms")
        } for row in data["venues"]]
        if not rows or len({row["scope"] for row in rows}) != len(rows):
            return missing
        events = [_venue(item, item["at"]) for item in data.get("events", [])[-50:] if isinstance(item, dict)]
        if any(_time(item["at"]) > heartbeat for item in events):
            return missing
        jobs = data.get("managed_jobs")
        return dict(rows=rows, events=events, managed_jobs=jobs if type(jobs) is bool else None, stale=False)
    except FileNotFoundError:
        return dict(missing, stale=False)
    except INVALID:
        return missing


def host_metrics(root):
    """Measure only the local profile volume, host RAM and this Windows session."""
    free = memory = desktop = None
    try:
        free = shutil.disk_usage(root if root.exists() else root.parent).free
    except OSError:
        pass
    if os.name == "nt":
        try:
            class Memory(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                            ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                            ("other", ctypes.c_uint64 * 5)]
            info = Memory()
            info.length = ctypes.sizeof(info)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
                memory = info.available
            wts = ctypes.windll.wtsapi32
            ptr, size = ctypes.c_void_p(), ctypes.c_uint32()
            # Current session, WTSConnectState. No user identity or credentials.
            if wts.WTSQuerySessionInformationW(None, -1, 8, ctypes.byref(ptr), ctypes.byref(size)):
                try:
                    if size.value == 4:
                        desktop = ctypes.c_int.from_address(ptr.value).value == 0
                finally:
                    wts.WTSFreeMemory(ptr)
        except (OSError, AttributeError):
            pass
    else:
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    memory = int(line.split()[1]) * 1024
                    break
        except (OSError, IndexError, ValueError):
            pass
    return dict(free_bytes=free, available_bytes=memory, desktop=desktop)


def host_issues(metrics, at):
    if metrics["free_bytes"] is not None and metrics["free_bytes"] < LOW_BYTES:
        yield _event("Disk", "DEGRADED", "LOW_DISK", at)
    if metrics["desktop"] is False:
        yield _event("Windows", "DEGRADED", "SESSION_DISCONNECTED", at)


def service_event(state, code, at, retry):
    return _event("Service", state, code, at, retry)


def _history(root):
    try:
        data = lock.read_json(root, "incidents.json")
    except FileNotFoundError:
        return []
    if data["profile"] != lock._profile(root) or data["version"] != 1 or not isinstance(data["items"], list):
        raise ValueError("Invalid incident history")
    return [_event(**row) for row in data["items"][-HISTORY_LIMIT:]]


def _incident_key(item):
    return (item["scope"], item["state"], item["code"])


def record(root, *, events=(), metrics=None, venue_events=()):
    """Keep a bounded history across child generations, independent of the application stores."""
    try:
        with lock.exclusive(root, "incidents"):
            history = _history(root)
            before = history.copy()
            last = {item["scope"]: item for item in history}
            for event in events:
                previous = next((row["state"] for row in reversed(history)
                                 if row["scope"] == "Service" and row["state"] in ("READY", "DEGRADED")), None)
                if event["code"] == "READY" and previous == "DEGRADED":
                    event = dict(event, code="RECOVERED")
                prev = last.get(event["scope"])
                if prev is None or _incident_key(event) != _incident_key(prev):
                    history.append(event)
                    last[event["scope"]] = event
            # A heartbeat republishes a sliding window of prior transitions.
            # Do not replay its older states as new incidents.
            for item in venue_events:
                prev = last.get(item["scope"])
                if item in history or (prev and item["at"] < prev["at"]):
                    continue
                if prev is None or _incident_key(item) != _incident_key(prev):
                    history.append(item)
                    last[item["scope"]] = item
            if metrics:
                stamp = now().isoformat()
                active = {row["scope"]: row for row in host_issues(metrics, stamp)}
                for scope, field, resolved in (("Disk", "free_bytes", "DISK_OK"), ("Windows", "desktop", "SESSION_ACTIVE")):
                    previous = last.get(scope, {}).get("code")
                    if scope in active and active[scope]["code"] != previous:
                        history.append(active[scope])
                        last[scope] = active[scope]
                    elif (scope not in active and metrics[field] is not None
                          and previous in ("LOW_DISK", "SESSION_DISCONNECTED")):
                        resolved_event = _event(scope, "READY", resolved, stamp)
                        history.append(resolved_event)
                        last[scope] = resolved_event
            if history != before:
                history.sort(key=lambda row: row["at"])
                lock.write_json(root, "incidents.json", dict(version=1, profile=lock._profile(root),
                                                            items=history[-HISTORY_LIMIT:]))
        return True
    except INVALID:
        return False


def operator(root, state):
    return record(root, events=[_event("Operator", "STARTING" if state == "RUNNING" else "STOPPING",
                                       state, now().isoformat())])


def explain(item):
    code = item["code"]
    if item["scope"] in VENUES and code not in FAILURES:
        title = code.replace("_", " ").capitalize()
        if code in {"SESSION_CLOSED", "WEEKEND", "HOLIDAY", "BREAK", "WAITING_FOR_OPEN", "OUTSIDE_SESSION"}:
            action = "Wait for the next session. No retrospective trade will be placed."
        elif code in {"UNKNOWN_CALENDAR", "CALENDAR_CHANGED", "CLOCK_UNCERTAIN", "CLOCK_SKEW"}:
            action = "Verify the dated venue calendar and system time before relying on this session."
        elif code in {"WAITING_FOR_DATA", "DATA_STALE", "NO_DATA"}:
            action = "Check data freshness and continuity before using this venue."
        else:
            action = "Check this venue’s local schedule and next retry. Broker actions are disabled."
    else:
        title, action = HELP.get(code, HELP["UNKNOWN"])
    return item | dict(title=title, action=action)


def job_status(state, report):
    if state in {"STOPPED", "STOPPING"}:
        return "disabled"
    if report["managed_jobs"] is None:
        return "unknown"
    return "local only" if report["managed_jobs"] and state == "READY" else "disabled"


def snapshot(root, read_status):
    """Project a safe, database-independent view from current evidence and prior incidents."""
    stamp = now().isoformat()
    metrics = host_metrics(root)
    issues = list(host_issues(metrics, stamp))
    heartbeat = generation = None
    intent = "UNKNOWN"
    try:
        status = read_status(root)
        state, intent = status["state"], status["intent"]
        if state not in STATES or intent not in {"RUNNING", "PAUSED", "STOPPED", "DISABLED"}:
            raise ValueError("Invalid service state")
        generation = status.get("generation")
        if status.get("heartbeat"):
            heartbeat = _time(status["heartbeat"]).isoformat()
        code = service_code(root, state, status.get("reason"), generation)
        if state == "STOPPED" and intent in {"DISABLED", "PAUSED"}:
            code = intent
        service = service_event(state, code, heartbeat or stamp, status.get("next_retry"))
    except INVALID:
        status, generation, intent, heartbeat = {}, None, "UNKNOWN", None
        service = service_event("DEGRADED", "STORAGE_BLOCKED", stamp, None)
    report = venues(root, generation)
    if generation and report["stale"]:
        issues.append(service_event("DEGRADED", "VENUE_STALE", stamp, None))
    if service["state"] == "DEGRADED":
        issues.insert(0, service)
    issues.extend(row for row in report["rows"] if row["state"] == "DEGRADED")
    readable = status.get("inbox_ok") is not False
    try:
        history = _history(root)
    except INVALID:
        history, readable = [], False
    if not readable:
        issues.append(service_event("DEGRADED", "INBOX_BLOCKED", stamp, None))
    for item in report["events"]:
        if item not in history:
            history.append(item)
    history.sort(key=lambda item: item["at"], reverse=True)
    return dict(at=stamp, service=explain(service), intent=intent, heartbeat=heartbeat,
                jobs=job_status(service["state"], report),
                metrics=metrics, venues=[explain(v) for v in report["rows"]],
                issues=[explain(i) for i in issues], history=[explain(i) for i in history[:HISTORY_LIMIT]])
