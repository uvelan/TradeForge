"""Cross-session review of finished, reconciled paper accounts only."""

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from statistics import fmean
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from . import db, domain
from . import forward_store as store
from .analysis_evidence import canonical
from .forward_engine import comparison
from .portfolio_risk import Contract, STEP
from .portfolio_routes import checked
from .schemas import JournalInput, Tag
from .strategy_evidence import fingerprint

router = APIRouter(prefix="/api/paper/forward/review")
Run = Annotated[str, Field(pattern=r"^FW-[a-f0-9]{32}$")]


class Selection(Contract):
    runs: list[Run] = Field(min_length=1, max_length=12)


class Lesson(Contract):
    run: Run
    chain: str = Field(pattern=r"^[a-f0-9]{64}$")
    seq: int = Field(ge=1, le=2**53 - 1)
    revision: int = Field(ge=0, le=2**31 - 1)
    verdict: Literal["FOLLOWED_PLAN", "DEVIATION", "UNCERTAIN"]
    note: str = Field(min_length=5, max_length=2000)
    tags: list[Tag] = Field(default_factory=list, max_length=8)


@router.get("/accounts")
def accounts(before: int = Query(2**63 - 1, ge=1, le=2**63 - 1)):
    return db.rows(
        """SELECT f.id,f.rowid AS cursor,h.status,
        json_extract(f.spec,'$.request.name') AS name,
        json_extract(f.spec,'$.feed') AS feed,
        json_extract(f.spec,'$.config.start_ms') AS start,
        json_extract(h.state,'$.manual') AS managed,
        json_extract(h.state,'$.closed') AS trades
        FROM forward_runs f JOIN forward_heads h ON h.run=f.id
        WHERE f.rowid<? AND f.mode='FORWARD' AND h.error IS NULL
        AND h.status IN ('COMPLETE','HALTED','INTERRUPTED')
        ORDER BY f.rowid DESC LIMIT 50""",
        (before,),
    )


def metrics(trades):
    net = peak = drawdown = streak = longest = 0
    wins = losses = positive = negative = 0
    for trade in trades:
        pnl = trade["net"]
        net += pnl
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
        streak = streak + 1 if pnl < 0 else 0
        longest = max(longest, streak)
        wins += pnl > 0
        losses += pnl < 0
        positive += max(pnl, 0)
        negative += max(-pnl, 0)
    n = len(trades)
    return {
        "closed": n,
        "wins": wins,
        "losses": losses,
        "flat": n - wins - losses,
        "net": net,
        "fees": sum(t["fees"] for t in trades),
        "closed_drawdown": drawdown,
        "longest_loss_streak": longest,
        "expectancy": round(net / n, 2) if n else None,
        "profit_factor": round(positive / negative, 4) if negative else None,
        "mean_r": round(fmean(t["net"] / t["risk"] for t in trades), 4) if n else None,
    }


def split(trades, field):
    groups = defaultdict(list)
    for trade in trades:
        groups[trade[field]].append(trade)
    return [{"group": key, **metrics(rows)} for key, rows in sorted(groups.items())]


def project(conn, row, spec, state, remaining, on_executable=None):
    key = row["id"]
    active, closed = {}, []

    def collect(event):
        kind = event["kind"]
        if kind not in ("ENTRY", "REDUCE", "CLOSE"):
            return
        order = event["order_id"]
        if kind == "ENTRY":
            active[order] = [event]
            return
        fills = active[order]
        fills.append(event)
        if kind != "CLOSE":
            return
        if len(closed) >= remaining:
            raise ValueError(
                "Review limit is 2,000 closed trades. Select fewer sessions."
            )
        entry = active.pop(order)[0]
        fees = sum(f["fee"] for f in fills)
        gross = sum(f["gross"] for f in fills[1:])
        if (
            gross - fees != event["net"]
            or sum(f["quantity"] for f in fills[1:]) != entry["quantity"]
            or entry["risk"] <= 0
        ):
            raise ValueError("Closed trade failed reconciliation")
        closed.append(
            {
                "run": key,
                "seq": event["seq"],
                "order": order,
                "symbol": entry["symbol"],
                "side": entry["side"],
                "strategy": entry["origin"].get("version", "Manual"),
                "opened": entry["ms"],
                "closed": event["ms"],
                "day": datetime.fromtimestamp(event["ms"] // 1000, UTC)
                .date()
                .isoformat(),
                "reason": event["reason"],
                "net": event["net"],
                "gross": gross,
                "fees": fees,
                "risk": entry["risk"],
                "r": round(event["net"] / entry["risk"], 4),
                "fills": fills,
            }
        )

    receipt = store.reconcile(conn, row, spec, state, collect, on_executable)
    summary = metrics(closed)
    if (
        active
        or summary["closed"] != state["closed"]
        or summary["fees"] != state["fees"]
        or summary["net"] != receipt["cash"] - state["limits"]["capital_cents"]
    ):
        raise ValueError("Session totals failed reconciliation")
    session = {
        "run": key,
        "recording": row["recording"],
        "name": spec["request"]["name"],
        "start": spec["config"]["start_ms"],
        "through": state["cursor"],
        "status": state["status"],
        "halt": state["halt"],
        "late": state["ignored_late"],
        "summary": summary,
        "receipt": receipt,
        "benchmark": comparison(state, spec["benchmark"]),
    }
    return session, closed


def eligible(conn, key):
    row, spec, state = store.read(conn, key)
    if (
        row["mode"] != "FORWARD"
        or row["error"]
        or state["positions"]
        or state["orders"]
        or state["status"] not in ("COMPLETE", "HALTED", "INTERRUPTED")
    ):
        raise ValueError("Use finished, flat forward accounts only")
    rec = store.source(conn, row["recording"])
    if rec["feed_id"] != spec["feed"] or rec["until_ms"] != spec["until"]:
        raise ValueError("Pinned recording changed")
    return row, spec, state


def diagnostics(sessions, trades, digest):
    """Bridge mid-price P&L to ledger net. Preserve half cents in integer units."""
    spread = slippage = midpoint = 0
    lags = []
    for trade in trades:
        for fill in trade["fills"]:
            q = fill["quote"]
            buy = fill["side"] == "BUY"
            sign = 1 if buy else -1
            units = fill["quantity"] // STEP
            executable = q["ask"] if buy else q["bid"]
            spread += (q["ask"] - q["bid"]) * units
            slippage += sign * (fill["price"] - executable) * units
            midpoint -= sign * (q["ask"] + q["bid"]) * units
            lags.append(q["received"] - q["ms"])
    fees = sum(t["fees"] for t in trades)
    if midpoint - spread - 2 * (slippage + fees) != 2 * sum(t["net"] for t in trades):
        raise ValueError("Fill cost attribution failed reconciliation")
    lags.sort()
    cohorts = []
    if len(sessions) >= 2:
        cut = len(sessions) // 2
        for period in (sessions[:cut], sessions[cut:]):
            keys = {s["run"] for s in period}
            cohorts.append({
                "start": period[0]["start"],
                "through": period[-1]["through"],
                "sessions": len(period),
                "late": sum(s["late"] for s in period),
                **metrics([t for t in trades if t["run"] in keys]),
            })
    result = {
        "schema": "paper-execution-attribution-v1",
        "review_digest": digest,
        "fills": len(lags),
        "midpoint_half_cents": midpoint,
        "spread_half_cents": spread,
        "slippage_cents": slippage,
        "fee_cents": fees,
        "p95_receipt_ms": lags[(95 * len(lags) - 1) // 100] if lags else None,
        "max_receipt_ms": lags[-1] if lags else None,
        "cohorts": cohorts,
    }
    return {**result, "digest": fingerprint(result)}


@router.post("")
def report(selection: Selection):
    with checked(), db.transaction() as conn:
        if len(set(selection.runs)) != len(selection.runs):
            raise ValueError("Duplicate session")
        conn.execute("BEGIN")
        rows = sorted(
            (eligible(conn, key) for key in selection.runs),
            key=lambda item: item[1]["config"]["start_ms"],
        )
        sessions, trades, lessons = [], [], []
        profile = None
        for row, spec, state in rows:
            cfg = spec["config"]
            current = {
                "feed": spec["feed"],
                "symbols": cfg["symbols"],
                "limits": cfg["limits"],
                "versions": cfg["versions"],
                "managed": state["manual"],
            }
            if profile and profile != current:
                raise ValueError(
                    "Match the feed, ordered symbols, strategy versions, limits and operator involvement"
                )
            profile = current
            if sessions and cfg["start_ms"] <= max(
                sessions[-1]["through"], sessions[-1]["start"]
            ):
                raise ValueError("Overlapping sessions cannot be pooled")
            session, items = project(conn, row, spec, state, 2000 - len(trades))
            sessions.append(session)
            trades.extend(items)
            for lesson in conn.execute(
                """SELECT payload,journal_id,revision FROM forward_lessons
                WHERE run=? ORDER BY seq,revision""",
                (row["id"],),
            ):
                lessons.append(
                    {
                        **json.loads(lesson["payload"]),
                        "revision": lesson["revision"],
                        "journal_id": lesson["journal_id"],
                    }
                )
    evidence = {
        "schema": "forward-review-v1",
        "profile": profile,
        "sessions": sessions,
        "summary": metrics(trades),
        "trades": trades,
        "groups": {
            k: split(trades, k) for k in ("symbol", "side", "strategy", "reason", "day")
        },
    }
    latest = {(item["run"], item["seq"]): item for item in lessons}
    tags = Counter(tag for item in latest.values() for tag in item["tags"])
    digest = fingerprint(evidence)
    return {
        **evidence,
        "digest": digest,
        "execution": diagnostics(sessions, trades, digest),
        "lessons": lessons,
        "reviewed": len(latest),
        "tags": dict(tags.most_common()),
    }


@router.post("/lessons")
def save(lesson: Lesson):
    # Expensive tape verification must not block the recorder's writer transaction.
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN")
        row, spec, state = eligible(conn, lesson.run)
        if row["chain"] != lesson.chain:
            raise ValueError("Ledger changed. Refresh the review.")
        _, trades = project(conn, row, spec, state, 2000)
        if not any(t["seq"] == lesson.seq for t in trades):
            raise ValueError("Select a verified closed trade")
    payload = canonical({**lesson.model_dump(), "tags": sorted(set(lesson.tags))})
    with checked(), db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current, _, _ = eligible(conn, lesson.run)
        if current["chain"] != lesson.chain:
            raise ValueError("Ledger changed during verification")
        last = conn.execute(
            """SELECT * FROM forward_lessons WHERE run=? AND seq=?
            ORDER BY revision DESC LIMIT 1""",
            (lesson.run, lesson.seq),
        ).fetchone()
        if last and last["payload"] == payload:
            uid = last["journal_id"]
        else:
            if lesson.revision != (last["revision"] if last else 0):
                raise ValueError("Another review was saved. Refresh before revising.")
            previous = " · revises " + last["journal_id"] if last else ""
            entry = JournalInput(
                kind="R",
                title=f"Forward paper · {lesson.verdict} · {lesson.run[3:10]}",
                content=f"{lesson.note}\nForward {lesson.run} · close {lesson.seq} · ledger {lesson.chain}{previous}",
                tags=sorted({"forward", *lesson.tags}),
            )
            uid = domain.insert_journal(conn, entry)[0]
            conn.execute(
                "INSERT INTO forward_lessons VALUES(?,?,?,?,?)",
                (lesson.run, lesson.seq, lesson.revision + 1, uid, payload),
            )
    try:
        domain.journal_materialize()
    except OSError as exc:
        raise HTTPException(
            503,
            f"Saved {uid} in SQLite. Journal file refresh failed. Retry the same save.",
        ) from exc
    return {"journal_id": uid}
