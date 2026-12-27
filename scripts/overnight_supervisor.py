from datetime import date, datetime, timezone
import json, os, sqlite3, time
from pathlib import Path
from contextlib import closing
from uuid import uuid4

STALE_MS = 30_000

STATES = {"RUNNING", "PAUSED", "EMERGENCY", "OFF"}
TERMINAL = {"stopped", "max_restarts", "manual_stop", "emergency", "weekend", "expired_day"}

def _is_day(v: object) -> bool:
    if not isinstance(v, str) or len(v) != 10:
        return False
    try:
        return date.fromisoformat(v).isoformat() == v
    except ValueError:
        return False

def _valid(s: object) -> bool:
    return (isinstance(s, dict) and s.get("state") in STATES
            and s.get("order_authority") is False and s.get("mode") == "PAPER"
            and ("cutoff_before_ms" not in s or
                 (type(s["cutoff_before_ms"]) is int and 2000 <= s["cutoff_before_ms"] <= 7200000))
            and all(isinstance(s.get(k), bool) for k in ("demo", "flat", "eligible", "registered", "stopped"))
            and all(isinstance(s.get(k), str) and s[k] == s[k].strip() and bool(s[k]) for k in ("profile", "plan", "revision"))
            and (s.get("oldest") is None or _is_day(s.get("oldest"))))

def _touch_stop(base: Path, day: str) -> None:
    p = base / day / "stop"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("stop\n", encoding="utf-8")

def durable_save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid4().hex)
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(7):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 6:
                    raise
                time.sleep(.05 * (attempt + 1))
        if os.name == "posix":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)


def _write_state(base: Path, phase: str, hb: int, day: str, retries: int, **progress) -> None:
    try:
        durable_save(base / "supervisor.json", dict(phase=phase, last_heartbeat=hb, day=day,
                                                   retries=retries, **progress))
    except OSError as error:
        print("SUPERVISOR_PUBLICATION_DEGRADED", type(error).__name__, flush=True)


def session_key(book):
    return [book["started_ms"], book["run"], book["config"]["revision"]]


def _progress(base, child, ms):
    """Only the worker's committed book counts as progress. Never trust a UI projection."""
    try:
        book = json.loads((base / child["day"] / "book.json").read_bytes())
        stamp = book["updated_ms"]
        if type(stamp) is not int:
            return "invalid", None
        if not child["writer"] or book.get("writer") != child["writer"]:
            if ("progress" not in child and stamp < child["launch"]
                    and ms-child["launch"] <= STALE_MS):
                return "starting", None
            return "wrong_writer", stamp
        key = session_key(book)
        day = datetime.fromtimestamp(key[0]/1000, timezone.utc).date().isoformat()
        if (day != child["day"] or book["version"] != 3 or book["order_authority"] is not False
                or book["diagnostic_only"] is not True or key != child.setdefault("session", key)):
            return "wrong_session", stamp
        if stamp > ms or stamp < max(child.get("progress", 0), key[0], child["launch"]):
            return "clock_reversed", stamp
        child["progress"] = stamp
        child["revision"] = book["control_revision"]
        child["protecting"] = (book.get("research_invalid") or book.get("reconciliation")
                               or book["status"] in {"DRAINING", "STOPPED"})
        if ms-stamp > STALE_MS:
            return "stale", stamp
        protected = book.get("protected_ms")
        if type(protected) is not int or not child.get("blocked_at", child["launch"]) <= protected <= stamp:
            return "recovering", stamp
        return "fresh", stamp
    except FileNotFoundError:
        return ("starting" if "progress" not in child and ms-child["launch"] <= STALE_MS
                else "missing"), None
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return "invalid", None


def _observe(base, child, phase, ms, snap, pin):
    health, stamp = _progress(base, child, ms)
    if health not in {"fresh", "starting"}:
        if health != child.get("health"):
            print("OVERNIGHT_DEGRADED", child["day"], health, flush=True)
        if phase in {"running", "paused_protect"}:
            phase = "degraded"
    child["health"] = health
    blocked = (phase != "running" or health != "fresh" or child["protecting"]
               or not snap["registered"] or not snap.get("ready", True)
               or pin != [snap["profile"], snap["plan"], snap["revision"]]
               or child["revision"] != snap["revision"] or child["session"][2] != snap["plan"])
    if blocked:
        child.setdefault("blocked_at", ms)
    else:
        child.pop("blocked_at", None)
    gate = dict(writer=child["writer"], day=child["day"], session=child.get("session"),
                revision=child.get("revision"), checked_ms=ms, blocked=bool(blocked))
    try:
        durable_save(base / "admission.json", gate)
    except OSError:
        child.setdefault("blocked_at", ms)
        # A previous grant may still be readable. Revoke it or latch a drain.
        try:
            (base / "admission.json").unlink(missing_ok=True)
        except OSError:
            _touch_stop(base, child["day"])
        phase, blocked = "admission_write_error", True
    return phase, dict(worker_health=health, worker_day=child["day"], worker_ms=stamp,
                       worker_age_ms=None if stamp is None else ms-stamp, admissions_blocked=bool(blocked))

def _lock(base: Path):
    conn = sqlite3.connect(base / "supervisor.db", timeout=0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=0")
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.execute("BEGIN EXCLUSIVE")
        conn.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        row = conn.execute("SELECT v FROM kv WHERE k='meta'").fetchone()
        conn.execute("COMMIT")
        meta = json.loads(row[0]) if row else {"day": "", "retries": 0, "started": False, "pin": None, "published": ""}
        return conn, meta
    except sqlite3.OperationalError:
        conn.close(); return None

def _save(conn: sqlite3.Connection, meta: dict) -> None:
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT OR REPLACE INTO kv(k,v) VALUES('meta',?)", (json.dumps(meta, sort_keys=True),))
    conn.execute("COMMIT")

def _now(clock) -> tuple[int, str, bool, bool]:
    ms = int(clock())
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return ms, dt.strftime("%Y-%m-%d"), dt.weekday() < 5, (dt.hour, dt.minute) >= (20, 44)

def entry_closed(ms, snap):
    # Match ai_comparison.start's UTC admission window. Open holds have a later drain.
    return ms % 86400000 >= (20 * 60 + 45) * 60000 - snap.get("cutoff_before_ms", 300000)

def _needs_drain(meta, snap, stop_latched, weekday, expired):
    return (snap["state"] in {"EMERGENCY", "OFF"} or stop_latched or expired or not weekday
            or not snap["eligible"] or (snap["state"] == "RUNNING" and not snap["demo"])
            or (meta["pin"] and meta["pin"][:2] != [snap["profile"], snap["plan"]]))

def _follow_controls(conn, meta, snap):
    """Advance only through a directly observed pause or its matching resume."""
    pin = meta["pin"]
    if not pin or pin[:2] != [snap["profile"], snap["plan"]] or not snap["eligible"]:
        return
    state = snap["state"]
    prior = meta.get("control", "RUNNING")
    if (snap.get("previous") == pin[2] and {state, prior} == {"RUNNING", "PAUSED"}
            and (state == "PAUSED" or snap["demo"])):
        meta.update(pin=[*pin[:2], snap["revision"]], control=state)
        _save(conn, meta)


def _launch(base, conn, meta, snap, pin, day, weekday, expired, stop_latched, allow_renewal, inspect, renew, spawn, clock):
    if (base / "worker.sqlite3").exists():
        try:
            with closing(sqlite3.connect(base / "worker.sqlite3", timeout=0)) as probe:
                probe.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            return "worker_busy", None
    orphan = snap["oldest"] is not None
    if not orphan:
        if snap["state"] == "EMERGENCY":
            _touch_stop(base, day); return "emergency", None
        if stop_latched: return "manual_stop", None
        if snap["state"] == "PAUSED": return "paused", None
        if snap["state"] != "RUNNING": return "desk_off", None
        if not weekday: return "weekend", None
        ms, current_day, _, _ = _now(clock)
        if expired or current_day != day or entry_closed(ms, snap): return "expired_day", None
        if meta["pin"] is not None and meta["pin"] != pin: return "pin_mismatch", None
        if not (snap["demo"] and snap["eligible"]): return "ineligible", None
        if not snap["registered"]:
            if not (allow_renewal is True and snap["flat"] is True): return "missing_registry", None
            try:
                if renew(snap, day) is not True: return "renew_failed", None
            except Exception:
                return "renew_failed", None
            try: s2 = inspect()
            except Exception: return "reinspect_error", None
            ms, d2, w2, e2 = _now(clock)
            if (not _valid(s2) or d2 != day or not w2 or e2 or (base / "stop").exists() or (base / day / "stop").exists()
                    or s2["state"] != "RUNNING" or not (s2["demo"] and s2["eligible"] and s2["registered"] and s2["flat"])
                    or s2["oldest"] is not None or s2["stopped"] or [s2["profile"], s2["plan"], s2["revision"]] != (meta["pin"] or pin)):
                if isinstance(s2, dict) and s2.get("state") == "EMERGENCY": _touch_stop(base, day)
                return "reinspect_blocked", None
            snap = s2
            if entry_closed(ms, snap): return "expired_day", None
        if not snap.get("ready", True):
            return "awaiting_recorder", None
        if meta["pin"] is None: meta["pin"] = pin
    elif _needs_drain(meta, snap, stop_latched, weekday, expired):
        _touch_stop(base, snap["oldest"])
    if meta["started"]:
        if meta["retries"] >= 3: return "max_restarts", None
        meta["retries"] += 1
    meta["started"] = True; _save(conn, meta)
    try: return ("orphan_protect" if orphan else "running"), spawn()
    except Exception: return "spawn_error", None

def run(base: Path, inspect, renew, spawn, publish, *, allow_renewal=False,
        continuous=False, clock=lambda: time.time_ns() // 1_000_000, sleep=time.sleep, once=False) -> str:
    base = Path(base); base.mkdir(parents=True, exist_ok=True)
    locked = _lock(base)
    if locked is None: return "duplicate_owner"
    conn, meta = locked; proc = None
    child = None
    last = 0
    try:
        while True:
            ms, day, weekday, expired = _now(clock)
            if meta["day"] > day or ms < last:
                if child:
                    _touch_stop(base, child["day"])
                _write_state(base, "clock_reversed", ms, day, meta["retries"])
                return "clock_reversed"
            last = ms
            if meta["day"] != day:
                meta.update(day=day, retries=0, started=False, published=""); _save(conn, meta)
            if proc is not None and proc.poll() is not None:
                proc = child = None
            stop_latched = (base / "stop").exists() or (base / day / "stop").exists()
            snap = None
            try: snap = inspect()
            except Exception: phase = "child_inspect_error" if proc is not None else "inspect_error"
            else:
                if _valid(snap):
                    _follow_controls(conn, meta, snap)
                if not _valid(snap):
                    if proc is not None and isinstance(snap, dict) and (snap.get("order_authority") is not False or snap.get("mode") != "PAPER"):
                        target = snap.get("oldest")
                        _touch_stop(base, target if _is_day(target) else day)
                        phase = "unsafe_drain"
                    else: phase = "child_invalid_snapshot" if proc is not None else "invalid_snapshot"
                elif proc is not None:
                    if _needs_drain(meta, snap, stop_latched, weekday, expired):
                        _touch_stop(base, snap["oldest"] or day)
                        phase = "emergency_drain" if snap["state"] == "EMERGENCY" else "draining"
                    else: phase = "paused_protect" if snap["state"] == "PAUSED" else "running"
                elif snap["stopped"] and not snap["oldest"]:
                    if meta["published"] != day:
                        try: publish(day); meta["published"] = day; _save(conn, meta); phase = "stopped"
                        except Exception: phase = "publish_error"
                    else: phase = "stopped"
                else:
                    phase, proc = _launch(base, conn, meta, snap, [snap["profile"], snap["plan"], snap["revision"]],
                                          day, weekday, expired, stop_latched, allow_renewal, inspect, renew, spawn, clock)
                    if proc is not None:
                        child = dict(day=snap["oldest"] or day, launch=ms,
                                     writer=getattr(proc, "writer_token", None))
            progress = {}
            if child:
                # inspect() may block while the worker is committing newer ticks.
                ms = int(clock())
                if ms < last:
                    _touch_stop(base, child["day"])
                    _write_state(base, "clock_reversed", ms, day, meta["retries"], admissions_blocked=True)
                    return "clock_reversed"
                if ms-last > STALE_MS:
                    phase = "stale_inspection"
                last = ms
                phase, progress = _observe(base, child, phase, ms, snap, meta["pin"])
            _write_state(base, phase, ms, day, meta["retries"], **progress)
            if once:
                return phase
            if proc is None and phase in TERMINAL:
                if not continuous or phase not in {"expired_day", "stopped", "weekend"} or (base / "stop").exists():
                    return phase
                sleep(30)
            else:
                sleep(5)
    finally: conn.close()
