"""Offline accelerated qualification. Invoke run() in a dedicated verification process.

The calendar probe checks all dates. The paper probes replay synthetic executable
quotes in selected windows with explicit gaps between windows, never filling the
intervening days with guessed prices. Assertions remain active under python -O.
"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

START = date(2025, 10, 20)
DAYS = 22
SPECIAL = "2025-10-21"
HOLIDAYS = ("2025-10-22", "2025-11-05")
BREAK_DAY = "2025-10-23"
SYMBOLS = ("AUDUSD", "EURUSD", "NSE", "BSE")
POLICY = dict(usd_cents=1_000_000, inr_paise=10_000_000, win_target=1, max_attempts=3,
              min_rr_bps=15000, retry_ms=0)
DAY = timedelta(days=1)


class QualificationError(RuntimeError):
    """A stable check code suitable for the evidence report."""


def _digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _expect(condition, code):
    if not condition:
        raise QualificationError(code)


def _blocked(*args, **kwargs):
    raise QualificationError("PROVIDER_ACCESS")


def _clock(day, hhmm, zone="Z"):
    return datetime.fromisoformat(f"{day}T{hhmm}:00{zone}")


def _ms(moment):
    return int(moment.timestamp() * 1000)


def _ist(day, hhmm):
    return _clock(day, hhmm, "+05:30")


def _fx_label(day):
    # Independent oracle at 05:00 UTC. The last opening on a weekend is Thursday.
    return "FX:" + str(day - (1 + max(0, day.weekday()-4))*DAY)


def _check(name, **details):
    return dict(name=name, status="PASS", **details)


def _calendar():
    from research_backend.app import db, paper_goals, venue_clock
    from research_backend.app.markets import automation, calendar

    calendar.save(calendar.Override(venue="BSE", day=BREAK_DAY, closed=False,
                                    breaks=[["11:00", "11:30"]], reference="synthetic"))
    nse = SimpleNamespace(enabled=True, venue="NSE", post_open=True, learning_review=True)
    bse = SimpleNamespace(enabled=True, venue="BSE", post_open=True, learning_review=True)
    timeline = []
    # Separate counter probes with synthetic unit results, never execution claims.
    counters, policy = {}, paper_goals.Policy(retry_ms=0)
    share = dict(venue="NSE", identity="b"*64, isin="INE000A01001")
    sibling = dict(venue="BSE", identity="c"*64, isin=share["isin"])
    locks = []
    with db.transaction() as conn:
        conn.execute("BEGIN")
        for i in range(DAYS):
            day = START + i*DAY
            text = str(day)
            now = _clock(day, "05:00")
            weekend = day.weekday() >= 5
            closed = weekend or text in HOLIDAYS
            special = text == SPECIAL
            states = {v: venue_clock.market(conn, v, now)["state"] for v in ("FX", "NSE", "BSE")}
            _expect(states == dict(FX="CLOSED" if weekend else "OPEN",
                                   NSE="CLOSED" if closed or special else "OPEN",
                                   BSE="CLOSED" if special else "OPEN" if text == BREAK_DAY else "UNKNOWN"),
                    "VENUE_STATE")
            sessions = {v: paper_goals.session_id({"venue": v}, _ms(now)) for v in states}
            _expect(sessions == dict(FX=_fx_label(day), NSE="NSE:"+text, BSE="BSE:"+text),
                    "SESSION_ID")
            rule, phases = venue_clock.india(conn, nse, now)
            _expect(rule and rule.closed == closed, "EXCHANGE_DAY")
            if not closed:
                opening = _ist(day, "13:45" if special else "09:15")
                closing = _ist(day, "14:45" if special else "15:30")
                since = _ms(opening)
                _expect(calendar.schedule_segments(rule, day) == [[since, _ms(closing)]],
                        "SESSION_HOURS")
                _expect(phases == [("PREMARKET", since-1800000, since),
                                   ("OPEN_REVIEW", since+360000, since+1800000),
                                   ("REVIEW", _ms(_ist(day, "18:00")), _ms(_ist(day+DAY, "00:00")))],
                        "RESEARCH_SCHEDULE")
                _expect(automation.due(nse, opening+timedelta(minutes=10)) == ["OPEN_REVIEW"],
                        "OPEN_REVIEW")
                _expect(not automation.due(nse, opening+timedelta(minutes=105)), "LATE_OPEN_REPLAY")
                _expect(automation.due(nse, _ist(day, "18:00")) == ["REVIEW"], "EVENING_REVIEW")
                _expect(venue_clock.market(conn, "NSE", opening)["state"] == "OPEN"
                        and venue_clock.market(conn, "NSE", closing)["state"] == "CLOSED", "NSE_BOUNDARY")
                probe = since+600000
                before = paper_goals.summary(counters, policy, share, probe)
                _expect(before["session_id"] == sessions["NSE"] and not before["attempts"]
                        and not before["reason"], "CASH_RESET")
                paper_goals.reserve(counters, policy, share, probe, text)
                paper_goals.close(counters, policy, share, probe+1, text, 1, "TARGET")
                locked = paper_goals.summary(counters, policy, share, probe+2)
                _expect(locked["reason"] == "WIN_TARGET_REACHED" and locked["session_id"] == sessions["NSE"]
                        and locked["attempts"] == locked["wins"] == 1, "CASH_LOCK")
                locks.append(locked["session_id"])
                if text == BREAK_DAY:
                    for hhmm in ("10:59", "11:30"):
                        _expect(paper_goals.reason(counters, policy, sibling, _ms(_ist(day, hhmm)))
                                == "ISSUER_LOCK", "SPLIT_SESSION_REENTRY")
            else:
                _expect(not phases and not automation.due(nse, _ist(day, "09:25")), "CLOSED_SLOT")
            if special:
                bse_rule, bse_phases = venue_clock.india(conn, bse, now)
                _expect(bse_rule and bse_phases == phases
                        and venue_clock.market(conn, "BSE", opening)["state"] == "OPEN"
                        and venue_clock.market(conn, "BSE", closing)["state"] == "CLOSED", "BSE_SPECIAL")
            elif text != BREAK_DAY:
                _expect(venue_clock.india(conn, bse, now) == (None, [])
                        and not automation.due(bse, _ist(day, "09:25")), "MISSING_CALENDAR")
            timeline.append(dict(day=text, sessions=sessions, states=states, phases=[list(p) for p in phases]))
        for hhmm, state, boundary in (("10:59", "OPEN", "11:00"), ("11:00", "CLOSED", "11:30"),
                                      ("11:30", "OPEN", "15:30")):
            value = venue_clock.market(conn, "BSE", _ist(BREAK_DAY, hhmm))
            _expect(value["state"] == state and value["next_ms"] == _ms(_ist(BREAK_DAY, boundary)),
                    "INTRADAY_BREAK")
        cuts = _fx_boundaries(conn)
    return _check("CALENDAR", sessions=len(timeline), weekends=sum(
        row["states"]["FX"] == "CLOSED" for row in timeline), holidays=list(HOLIDAYS),
        special=next(r["phases"] for r in timeline if r["day"] == SPECIAL),
        unknown_bse=sum(row["states"]["BSE"] == "UNKNOWN" for row in timeline),
        break_day=BREAK_DAY, late_starts=sum(bool(row["phases"]) for row in timeline),
        sessions_digest=_digest(timeline), boundaries=cuts, nse_goal_probes=locks)


def _fx_boundaries(conn):
    from research_backend.app import paper_goals, venue_clock

    cuts = []
    for sunday, hour in (("2025-10-26", "21:00"), ("2025-11-02", "22:00")):
        start = _clock(sunday, hour)
        before = start-timedelta(seconds=1)
        end = start+5*DAY
        old = "FX:"+str(start.date()-3*DAY)
        label = "FX:"+sunday
        item = {"venue": "FX", "identity": "a"*64}
        _expect(venue_clock.market(conn, "FX", before)["state"] == "CLOSED"
                and venue_clock.market(conn, "FX", before)["next_ms"] == _ms(start)
                and venue_clock.market(conn, "FX", start)["state"] == "OPEN"
                and venue_clock.market(conn, "FX", start)["next_ms"] == _ms(end)
                and venue_clock.market(conn, "FX", end)["state"] == "CLOSED", "FX_WEEK")
        _expect(paper_goals.session_id(item, _ms(before)) == old
                and paper_goals.session_id(item, _ms(start)) == label, "FX_OPEN_ID")
        # Controlled unresolved hold across a boundary. No simulated order at the weekend.
        policy = paper_goals.Policy(retry_ms=0)
        counters = {}
        reserved = _ms(start-3*DAY)
        paper_goals.reserve(counters, policy, item, reserved, "prior")
        carried = paper_goals.summary(counters, policy, item, _ms(start))
        _expect(carried["reason"] == "INSTRUMENT_BUSY" and carried["session_id"] == old,
                "OPEN_HOLD_RESET")
        paper_goals.cancel(counters, policy, item, _ms(start), "prior")
        free = paper_goals.summary(counters, policy, item, _ms(start))
        _expect(free["session_id"] == label and free["attempts"] == 0 and not free["reason"],
                "SETTLED_HOLD_RESET")
        cuts.append(dict(open_ms=_ms(start), close_ms=_ms(end), previous=old, current=label))
    return cuts


@contextmanager
def _fixture(root, symbols):
    from research_backend.app import config, db, paper_desk, paper_runtime
    from research_backend.app.markets import providers
    from scripts import paper_example

    root.mkdir()
    path = root / "bridge.db"
    start = _ms(_clock(START, "05:00"))
    with (patch.object(db, "DATABASE", path), patch.object(config, "DATABASE", path),
          patch.object(paper_example, "START", start), patch.object(paper_example, "DAY", str(START)),
          patch.object(providers, "env", _blocked), patch.object(providers, "client", _blocked),
          patch.object(providers, "read", _blocked), patch.object(providers, "load_kite", _blocked)):
        example = paper_example.Example(symbols)
        with patch.object(providers, "now", lambda: example.now):
            db.initialize()
            example.setup()
            example.warm()
            paper_runtime.change(paper_desk.Change(
                action="ENABLE", revision="0"*64, consent=True, policy=paper_desk.Limits(**POLICY),
                plan=example.config.revision, registry_id=example.config.registry_id,
                identities=list(example.ids.values())))
            yield example
            for table in ("market_ticket", "market_ticket_event", "market_capture",
                          "desk_forward", "market_quote"):
                _expect(not db.one("SELECT 1 FROM "+table+" LIMIT 1"), "NON_PAPER_WRITE")


def _pulse(example):
    from research_backend.app import paper_runtime

    owners = {k: ("1"*32, gen) for k, (gen, _) in example.books.items()}
    _expect(paper_runtime.tick(owners) == "MONITORING", "MONITORING")
    page = paper_runtime.snapshot("TEST")
    _expect(page["mode"] == "PAPER" and page["order_authority"] is False, "PAPER_MODE")
    return {r["symbol"] if r["venue"] == "FX" else r["venue"]: r for r in page["lanes"]}


def _audit(example):
    from research_backend.app.markets import stream_store

    summary = []
    for group in example.groups:
        stream = group["stream_id"]
        state = stream_store.audit(stream)
        rows = stream_store.replay(stream)
        _expect(state["seq"] == len(rows) and [r["seq"] for r in rows] == list(range(1, len(rows)+1)),
                "STREAM_SEQUENCE")
        _expect(state["segments"] >= 2 and state["max_rows"] == 6, "PHYSICAL_ROLLOVER")
        summary.append(dict(venue=group["venue"], seq=state["seq"], segments=state["segments"],
                            generation=state["generation"], gaps=state["gaps"], digest=_digest(rows)))
    return sorted(summary, key=lambda x: x["venue"])


def _mixed(example):
    from research_backend.app.markets import stream_store

    initial = _pulse(example)
    _expect(set(initial) == set(SYMBOLS), "MISSING_LANE")
    chosen = {name for name, row in initial.items() if row["status"] == "RESERVED"}
    blocked = set(initial) - chosen
    _expect(len(chosen) == 3 and {"EURUSD", "AUDUSD"} <= chosen
            and initial[next(iter(blocked))]["reason"] == "ISSUER_LOCK", "OVERLAP")
    other, = blocked
    for name, row in initial.items():
        label = _fx_label(START) if row["venue"] == "FX" else name+":"+str(START)
        _expect(row["session_id"] == label, "MIXED_SESSION")
    example.tick()
    opened = _pulse(example)
    _expect({k for k, v in opened.items() if v["status"] == "OPEN"} == chosen, "MIXED_FILL")
    targets = dict(AUDUSD=110346, EURUSD=110346, NSE=10510, BSE=10510)
    example.tick(targets)
    final = _pulse(example)
    _expect(all(final[k]["wins"] == final[k]["targets"] == 1 for k in chosen), "MIXED_WIN")
    previous = {k: stream_store.status(k)["segments"] for k in example.books}
    for _ in range(3):
        example.tick(targets)
        rows = _pulse(example)
        _expect(all(rows[k]["reason"] == "WIN_TARGET_REACHED" and rows[k]["attempts"] == 1
                    and rows[k]["wins"] == 1 and rows[k]["net"] == final[k]["net"] > 0
                    and rows[k]["session_id"] == initial[k]["session_id"] for k in chosen),
                "LOCK_LOST")
        _expect(rows[other]["reason"] == "ISSUER_LOCK" and not rows[other]["attempts"],
                "ISSUER_REENTRY")
    _expect(all(stream_store.status(k)["segments"] > n for k, n in previous.items()),
            "NO_LOCKED_ROTATION")
    return _check("MIXED", reserved=sorted(chosen), issuer_locked=other,
                  lanes={name: {k: row[k] for k in ("session_id", "wins", "attempts",
                         "reason", "net", "currency")} for name, row in sorted(rows.items())},
                  streams=_audit(example))


def _resume(example, day, declaration):
    from research_backend.app.markets import instrument_registry as registry, stream_store

    start = _ms(_clock(day, "05:00"))
    example.now = start
    registry.register(registry.Registration(day=str(day), instruments=[declaration]))
    example.now = start+182001  # Late acquisition publishes a bounded historical batch.
    stream, = example.books
    generation, prior = example.books[stream]
    current = stream_store.claim(stream, "1"*32)
    _expect(current["generation"] == generation+1 and current["cursor"] == prior, "LEASE_RESTART")
    generation += 1
    gap = dict(identity=example.ids["AUDUSD"], kind="GAP", reason="WINDOW_BOUNDARY",
               start_ms=prior, end_ms=start, observed_ms=start, received_ms=start, ordinal=0)
    stream_store.append(stream, "1"*32, generation, expected_cursor=prior, cursor=start, rows=[gap])
    example.books[stream] = generation, start
    example.prices = {"AUDUSD": 110040}
    # As on the first day in Example.warm(), the post-close bid must move
    # back inside the gap. Repeating the edge alone is not a retest.
    example.append([(start+i*60000+1000, {"AUDUSD": p}) for i, p in enumerate([110000, 110020, 110041])]
                   + [(example.now, example.prices)])


def _roll(example):
    from research_backend.app.markets import instrument_registry as registry

    first = registry.pinned(example.config.registry_id)["instruments"][0]
    declaration = {k: first[k] for k in registry.Declaration.model_fields}
    ids = []
    for index in range(DAYS):
        day = START + index*DAY
        if day.weekday() >= 5:
            continue
        if index:
            _resume(example, day, declaration)
        reserved = _pulse(example)["AUDUSD"]
        label = _fx_label(day)
        _expect(reserved["session_id"] == label and reserved["status"] == "RESERVED"
                and reserved["wins"] == 0 and reserved["attempts"] == 1, "FX_SESSION_RESET")
        example.tick()
        _expect(_pulse(example)["AUDUSD"]["status"] == "OPEN", "FX_FILL")
        example.tick({"AUDUSD": 110346})
        won = _pulse(example)["AUDUSD"]
        _expect(won["wins"] == won["targets"] == 1 and won["net"] == 291, "FX_WIN")
        locked = _pulse(example)["AUDUSD"]
        _expect(locked["session_id"] == label and locked["reason"] == "WIN_TARGET_REACHED"
                and locked["wins"] == locked["attempts"] == 1, "FX_REENTRY")
        ids.append(label)
    stream, = _audit(example)
    _expect(stream["gaps"] == len(ids)-1 and stream["generation"] == len(ids), "GAP_COUNT")
    return _check("FX_RESET", locks=ids, stream=stream)


@contextmanager
def _profile_environment(root):
    # On Windows, clearing and restoring the entire environment drops empty
    # variables from child processes, breaking Git's numbered config pairs.
    def scoped():
        return {k: v for k, v in os.environ.items()
                if k.startswith("TRADEFORGE_") or k == "LOCALAPPDATA"}

    previous = scoped()
    try:
        for name in previous:
            del os.environ[name]
        os.environ.update(LOCALAPPDATA=str(root), TRADEFORGE_STORAGE=str(root),
                          TRADEFORGE_DATA_DIR=str(root / "research"))
        yield
    finally:
        for name in scoped():
            del os.environ[name]
        os.environ.update(previous)


def _replay():
    """Use temporary roots even when the calling verifier already isolated this process."""
    with TemporaryDirectory(prefix="tf-calendar-") as folder:
        root = Path(folder)
        with (_profile_environment(root),
              patch.object(socket.socket, "connect", _blocked),
              patch.object(socket, "getaddrinfo", _blocked)):
            with _fixture(root / "fx", ["AUDUSD"]) as example:
                schedule = _calendar()
                roll = _roll(example)
            with _fixture(root / "mixed", SYMBOLS) as example:
                mixed = _mixed(example)
    inputs = dict(start=str(START), days=DAYS, special=SPECIAL, holidays=HOLIDAYS, split=BREAK_DAY,
                  symbols=SYMBOLS, policy=POLICY, streams=mixed["streams"]+[roll["stream"]])
    checks = [schedule, mixed, roll]
    return dict(status="PASS", mode="SYNTHETIC", order_authority=False, from_day=str(START),
                to_day=str(START+(DAYS-1)*DAY), days=DAYS, checks=checks, input_digest=_digest(inputs),
                timeline_digest=_digest(checks), limitations=["DISPOSABLE_SQLITE", "CONTROLLED_QUOTES",
                "CALENDAR_PROBES_ONLY_OUTSIDE_TICK_WINDOWS", "NO_REAL_FEED", "NO_WALL_CLOCK_SOAK"])


def run():
    """Return reproducible evidence or a stable failure code, never paths or raw errors."""
    try:
        return _replay()
    except QualificationError:
        raise
    except Exception:
        raise QualificationError("SESSION_REPLAY_FAILED") from None


def main():
    try:
        result = run()
    except QualificationError as exc:
        result = dict(status="FAIL", mode="SYNTHETIC", order_authority=False, reason=str(exc))
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
