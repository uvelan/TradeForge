"""Bounded local studies and immutable snapshots. No order or provider clients."""

import json
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter

from .. import db
from . import history, providers, research_coverage, research_lab
from .research_contracts import CoverageQuery
from . import research_experiments
from .. import research_lessons
from .company_evidence import Digest
from .contracts import canonical, check, digest

router = APIRouter(prefix="/research-lab")
router.include_router(research_experiments.router)
router.include_router(research_lessons.router)
RUN = "CASH_LAB_V1/"
COVERAGE = "CASH_COVERAGE_V2/"
SNAPSHOT = "CASH_SNAPSHOT_V2/"
AUDIT = "CASH_CHECK_V1/"
LIMIT = 500
_capacity = BoundedSemaphore(1)


def save(kind, data):
    key = digest([kind, data])
    with db.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO desk_report VALUES(?,?,?,?)", (key, kind, providers.now(), canonical(data))
        )
    return key


def read(kind, key):
    row = db.one("SELECT payload FROM desk_report WHERE id=? AND kind=?", (key, kind))
    check(row, "Unknown research report", 404)
    data = json.loads(row["payload"])
    check(digest([kind, data]) == key, "Stored report failed integrity checks", 409)
    return data


def summary(key, data):
    return dict(
        id=key,
        **{
            k: data[k]
            for k in (
                "study",
                "summary",
                "risk",
                "promotion",
                "order_authority",
                "limitations",
                "feature_digest",
                "version",
            )
            if k in data
        },
    )


@router.get("")
def catalog(venue: Literal["NSE", "BSE"]):
    from .. import research_jobs
    inventory = db.rows(
        """SELECT h.provider,h.symbol,count(*) AS sessions,min(day) AS first,max(day) AS last
        FROM market_hours h LEFT JOIN cash_revision r USING(id)
        WHERE venue=? AND basis='TRADE' AND provider IN ('KITE_NSE','KITE_BSE','UPSTOX','YAHOO','PUBLIC_NSE_COMMUNITY')
        AND coalesce(r.blocked,0)=0 AND missing=0 AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
        GROUP BY h.provider,h.symbol ORDER BY h.provider,h.symbol LIMIT 1001""",
        (venue,),
    )
    recent = db.rows(
        """SELECT id,created,json_extract(payload,'$.study.provider') AS provider,
                     json_extract(payload,'$.study.start') AS first,json_extract(payload,'$.study.end') AS last
                     FROM desk_report WHERE kind=? ORDER BY created DESC,id LIMIT 201""",
        (RUN + venue,),
    )
    brief = db.one(
        """SELECT id FROM desk_report WHERE kind=? AND
        json_extract(payload,'$.results.specialists') IS NOT NULL AND json_extract(payload,'$.skip') IS NULL
        ORDER BY created DESC,id LIMIT 1""",
        ("ROUTINE_" + venue,),
    )
    return {
        "inventory": inventory[:1000],
        "truncated": len(inventory) > 1000,
        "runs": recent[:200],
        "runs_truncated": len(recent) > 200,
        "jobs": research_jobs.recent(venue),
        "order_authority": False,
        "brief": read("ROUTINE_" + venue, brief["id"])["results"]["specialists"] if brief else None,
    }


@router.post("/coverage")
def coverage(query: CoverageQuery):
    check(_capacity.acquire(blocking=False), "A lab run is already active", 409)
    try:
        data = research_coverage.inspect(query).model_dump()
        return dict(data, id=save(COVERAGE + query.venue, data))
    finally:
        _capacity.release()


@router.get("/coverage/{venue}/{key}")
def saved_coverage(venue: Literal["NSE", "BSE"], key: Digest):
    return dict(read(COVERAGE + venue, key), id=key)


@router.get("/coverage/{venue}/{key}/signals")
def signal_windows(venue: Literal["NSE", "BSE"], key: Digest, offset: int):
    """Review raw historical signals even if an afternoon gap prevents v1 settlement."""
    return _review(venue, key, offset, read(COVERAGE + venue, key))


def _review(venue, key, offset, report):
    from . import research_facts, research_features, research_feed, research_specialists, research_stream

    check(0 <= offset < len(report["rows"]), "Invalid session offset")
    row = report["rows"][offset]
    check(row["session"] and row["status"] in ("COMPLETE", "PARTIAL"), "No usable revision", 409)
    session = history.read(row["session"])
    check(session["venue"] == venue and session["day"] == row["day"]
          and session["symbol"] == row["symbol"] and session["provider"] == report["query"]["provider"],
          "Session does not match receipt", 409)
    feed = research_feed.inspect(session, report, row)
    issuer = row["issuer"] if report["query"]["clock"] == "RECEIVED" else None
    if any(reason in feed["blockers"] for reason in ("listing_unavailable_or_changed", "calendar_changed",
                                                      "unsupported_provider")):
        issuer = None
    fundamentals = research_facts.fundamentals(issuer, session["start"]) if issuer else None
    headlines = research_facts.headlines(venue, [session["symbol"]], session["start"],
                                         listings={session["symbol"]: feed["listing_start"] if issuer else None})
    signals = research_stream.replay(session, volumes=research_features.prior_volumes(session, feed))
    sector = feed["sector"]
    refs = sector.get("prefix_candidates") or ([sector["session"]] if sector["status"] in ("matched", "partial") else [])
    sector_data = [history.read(ref) for ref in refs]
    for decision in signals:
        context = research_feed.at_cutoff(feed, decision["cutoff_ms"], sector_data)
        decision["review"] = research_specialists.review(decision, context, fundamentals, headlines)
        decision["risk_context"] = context
    return dict(coverage_id=key, session=row["session"], signals=signals,
                feed=feed, fundamentals=fundamentals, headlines=headlines,
                scope="Minute-close price and volume screen only. Arrival, eligibility and fills unverified.",
                promotion="BLOCKED", order_authority=False)


def scheduled_review(venue, provider, day, symbols):
    """Build a read-only previous-session briefing for the existing routine transaction."""
    from datetime import date
    from . import calendar

    previous = calendar.previous_session(venue, date.fromisoformat(day))
    check(previous is not None, "No verified previous trading date", 409)
    stamp = previous.isoformat()
    query = CoverageQuery(venue=venue, provider=provider, start=stamp, end=stamp, symbols=symbols,
                          clock="RECEIVED")
    check(_capacity.acquire(blocking=False), "A lab run is already active", 409)
    try:
        data = research_coverage.inspect(query).model_dump()
        key = digest([COVERAGE + venue, data])
        rows = []
        for index, row in enumerate(data["rows"]):
            item = dict(symbol=row["symbol"], status=row["status"], reason=row["reason"],
                        session=row["session"], last_window=None)
            if row["session"]:
                from fastapi import HTTPException
                try:
                    preview = _review(venue, key, index, data)
                    signals = preview["signals"]
                    item["last_window"] = signals[-1] if signals else None
                    item["feed_id"] = preview["feed"]["id"]
                except HTTPException:
                    item.update(status="UNAVAILABLE", reason="EVIDENCE_CHANGED")
            rows.append(item)
        # Embedded within the routine receipt only. A rejected lease publishes no side effects.
        return dict(day=stamp, provider=provider, rows=rows, coverage_digest=key, order_authority=False)
    finally:
        _capacity.release()


@router.post("/coverage/{venue}/{key}/snapshot")
def pin_review(venue: Literal["NSE", "BSE"], key: Digest, offset: int):
    check(_capacity.acquire(blocking=False), "A lab run is already active", 409)
    try:
        data = signal_windows(venue, key, offset)
        return dict(data, id=save(SNAPSHOT + venue, data))
    finally:
        _capacity.release()


@router.get("/snapshot/{venue}/{key}")
def saved_review(venue: Literal["NSE", "BSE"], key: Digest):
    return dict(read(SNAPSHOT + venue, key), id=key)


@router.post("")
def run(spec: research_lab.Study):
    result = evaluate(spec)
    return summary(save(RUN + spec.venue, result), result)


def evaluate(spec, *, direction="MIXED"):
    check(_capacity.acquire(blocking=False), "A lab run is already active", 409)
    try:
        names = ",".join("?" for _ in spec.symbols)
        keys = db.rows(
            f"""SELECT h.id FROM market_hours h LEFT JOIN cash_revision r USING(id)
            WHERE venue=? AND provider=? AND basis='TRADE' AND day BETWEEN ? AND ? AND symbol IN ({names})
            AND coalesce(r.blocked,0)=0 AND missing=0 AND json_extract(payload,'$.through')=json_extract(payload,'$.end')
            ORDER BY day,symbol,h.id LIMIT ?""",
            (spec.venue, spec.provider, spec.start, spec.end, *spec.symbols, LIMIT + 1),
        )
        check(0 < len(keys) <= LIMIT, "Select between 1 and 500 complete, undisputed sessions")
        sessions = [history.read(row["id"]) for row in keys]
        check(
            {s["symbol"] for s in sessions} == set(spec.symbols),
            "Missing all history for a requested symbol",
            409,
        )
        return research_lab.evaluate(spec, sessions, direction=direction)
    finally:
        _capacity.release()


def _diagnostics(key, data):
    from statistics import stdev
    from .research_monitor import monitor

    rows = data["rows"]
    study = data["study"]
    returns = [r["trade"]["net"] for r in rows if "trade" in r]
    observations = [
        dict(id=digest([r["session"], r["signal"]["at"]]),
             kind="PRICED" if "trade" in r else "UNPRICED" if r["reason"] == "Unpriced" else "RULE_REJECTION",
             net_paise=r.get("trade", {}).get("net")) for r in rows
    ]
    refs = data["sessions"]
    marks = ",".join("?" for _ in refs)
    stale = db.one(f"SELECT id FROM cash_revision WHERE blocked=1 AND id IN ({marks}) LIMIT 1", tuple(refs))
    cohort = dict(id=key, feed=study["provider"], horizon=research_lab.HOLD,
                  tariff=digest(study["tariffs"]) if study.get("tariffs") else None,
                  universe=digest([data["version"], sorted(refs), data.get("identities"),
                                   {k: v for k, v in study.items() if k not in ("trials", "slippage_bp", "tariffs")}]),
                  start=study["start"], end=study["end"], n=len(rows),
                  missing=sum(o["kind"] == "UNPRICED" for o in observations), priced=len(returns),
                  net=data["summary"]["total"]["net"],
                  slippage=sum(r["trade"]["slippage"] for r in rows if "trade" in r),
                  uncertainty=round(stdev(returns) * len(returns)**0.5) if len(returns) > 1 else None,
                  rejections=data["summary"]["rejected"], stale=bool(stale))
    return dict(cohort=cohort, monitor=monitor(observations))


@router.get("/{venue}/{key}")
def report(venue: Literal["NSE", "BSE"], key: Digest, offset: int = 0):
    data = read(RUN + venue, key)
    check(0 <= offset < len(data["rows"]), "Invalid decision offset")
    rows = data["rows"][offset : offset + 50]
    latest = db.one(
        "SELECT id FROM desk_report WHERE kind=? ORDER BY created DESC,id LIMIT 1", (AUDIT + key,)
    )
    info = summary(key, data)
    if "risk" in info:
        info["risk"] = dict(info["risk"], blockers=list(info["risk"]["blockers"]))
    verification = read(AUDIT + key, latest["id"]) if latest else None
    if "risk" in info and (
        not verification or not all(x["matched"] for x in verification["engines"].values())
    ):
        info["risk"]["blockers"].append("Independent fill checks missing or mismatched")
    return dict(
        **info,
        **_diagnostics(key, data),
        rows=rows,
        offset=offset,
        sessions=len(data["sessions"]),
        desk={d: data["desk"][d] for d in sorted({r["day"] for r in rows})},
        verification=verification,
    )


@router.post("/preview")
def preview(spec: research_lab.Study, direction: Literal["BUY", "SELL", "MIXED"] = "MIXED", offset: int = 0):
    # No persistent run or permission changes through assistant tools.
    check(0 <= offset <= 10000, "Invalid preview offset")
    data = evaluate(spec, direction=direction)
    fills = [dict(symbol=r["symbol"], **r["trade"]) for r in data["rows"] if "trade" in r]
    check(offset == 0 or offset < len(fills), "Preview offset past end")
    return dict(
        summary(digest(["PREVIEW", direction, spec.venue, data]), data),
        saved=False, direction=direction, offset=offset, count=len(fills), truncated=offset + 50 < len(fills),
        fills=fills[offset:offset + 50],
    )


@router.get("/{venue}/{key}/window")
def window(venue: Literal["NSE", "BSE"], key: Digest, offset: int):
    data = read(RUN + venue, key)
    check(0 <= offset < len(data["rows"]), "Invalid decision offset")
    row = data["rows"][offset]
    session = history.read(row["session"])
    signal = row["signal"]
    n = (signal["at"] - session["start"]) // research_lab.MINUTE
    bars = session["bars"][n - research_lab.WINDOW : n]
    check(research_lab.features(bars, len(bars)) == signal, "Feature inputs changed", 409)
    return {
        "symbol": row["symbol"],
        "session": row["session"],
        "provider": session["provider"],
        "cutoff": signal["at"],
        "columns": ["open_ms", "open_paise", "high_paise", "low_paise", "close_paise", "volume"],
        "bars": bars,
        "order_authority": False,
    }
