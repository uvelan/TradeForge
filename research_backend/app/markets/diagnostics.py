"""Read-only feed checks and replay-backed paper receipts. No order transport."""
import asyncio
import json

from fastapi import APIRouter, HTTPException

from .. import db
from . import forward, learning, portfolio, providers, safety, sources, tape
from .contracts import Selection, canonical, check, digest

router = APIRouter()


@router.post("/feeds/check")
async def feeds(stock: sources.Stock):
    check(stock.venue in ("NSE", "BSE"), "Choose a cash venue")

    async def probe(name):
        try:
            if name == "KITE":
                async with providers.client(stock.venue) as client:
                    selection = Selection(venue=stock.venue, symbols=[stock.symbol])
                    rows = await providers.snapshot(client, selection)
            else:
                rows = await sources.market_quotes([stock])
            q, = rows
            check(q["symbol"] == stock.symbol, "Symbol mismatch", 409)
            return dict(provider=name, quality=q["quality"], observed=q["observed"],
                        received=q["received"], delay_ms=q["received"] - q["observed"],
                        spread_paise=q["ask"] - q["bid"] if q["quality"] == "OBSERVED" else None)
        except HTTPException as exc:
            return dict(provider=name, quality="UNAVAILABLE", code=exc.status_code)
        except (KeyError, IndexError, AttributeError, ValueError, TypeError, OverflowError, TimeoutError):
            return dict(provider=name, quality="INVALID_RESPONSE")

    results = await asyncio.gather(probe("KITE"), probe("UPSTOX"))
    return await asyncio.to_thread(tape.report, "FEED_CHECK",
        dict(request=stock.model_dump(), checked=providers.now(), providers=results, routing=False))


@router.post("/forward/{key}/audit")
def audit(key: str):
    row = db.one("SELECT * FROM desk_forward WHERE id=?", (key,))
    check(row and row["status"] in ("HALTED", "COMPLETE", "RECONCILED"),
          "Finish paper exits before auditing", 409)
    try:
        state = safety.exposure(row)
    except (ValueError, TypeError, AttributeError, KeyError):
        raise HTTPException(409, "Invalid paper ledger") from None
    book = state["book"]
    check(not book["positions"], "Open risk cannot be reconciled", 409)
    session = state.get("exit_session", row["session"])
    proof = forward.replay(key, session, row["cursor"], final=True)
    check(all(proof["book"][field] == book[field] for field in ("cash", "positions", "fills", "closed")),
          "Frozen replay and ledger disagree", 409)
    ledger = digest(book)
    journal = db.one("""SELECT j.*, e.kind,e.title,e.content FROM paper_journal j
                        LEFT JOIN journal_entries e ON e.id=j.journal WHERE j.account=?""", (key,))
    if journal:
        expected = learning.paper_evidence(row, state)
        check(ledger == journal["ledger"] and journal["evidence"] == canonical(expected)
              and journal["kind"] == "R" and journal["title"] == f"{state['venue']} forward paper {key}"
              and journal["content"] == learning.paper_note(expected), "Linked journal differs", 409)
    captures = []
    fills = {}
    for source in dict.fromkeys([row["session"], session]):
        capture = db.one("SELECT provider,state,gaps,observations FROM market_capture WHERE id=?", (source,))
        reasons = db.rows("""SELECT reason,count(*) AS n FROM paper_evaluation
                             WHERE account=? AND session=? GROUP BY reason""", (key, source))
        quality = db.rows("""SELECT q.symbol, count(*) AS samples,
            count(DISTINCT CAST(q.observed/60000 AS INTEGER)) AS minutes,
            max(q.received-q.observed) AS worst_delay_ms, max(e.evaluated-q.received) AS worker_delay_ms,
            max(q.ask-q.bid) AS max_spread_paise, count(b.seq) AS with_depth
            FROM paper_evaluation e JOIN market_quote q USING(session,seq)
            LEFT JOIN desk_book b USING(session,seq)
            WHERE e.account=? AND e.session=? AND e.reason IN ('ELIGIBLE','EXPIRED') GROUP BY q.symbol""",
            (key, source))
        switches = db.rows("SELECT first_seq,mode FROM desk_transport WHERE session=? ORDER BY first_seq", (source,))
        captures.append(dict(capture, session=source, evaluations=reasons, observed=quality, transports=switches))
        # Read accepted observations once, even for dense quote archives.
        wanted = {(f["symbol"], f["at"]) for f in book["fills"]}
        if not wanted:
            continue
        with db.transaction() as conn:
            for q in conn.execute("""SELECT q.session,q.seq,q.symbol,q.observed,q.bid,q.ask,b.buy_qty,b.sell_qty
            FROM paper_evaluation e JOIN market_quote q USING(session,seq)
            LEFT JOIN desk_book b USING(session,seq)
            WHERE e.account=? AND e.session=? AND e.reason IN ('ELIGIBLE','EXPIRED')""",
                    (key, source)):
                identity = (q["symbol"], q["observed"])
                if identity in wanted:
                    fills.setdefault(identity, []).append(q)
    comparisons = []
    for fill in book["fills"]:
        quotes = fills.get((fill["symbol"], fill["at"]), [])
        entry = dict(fill)
        if len(quotes) == 1:
            quote = quotes[0]
            buying = fill["side"] == 1
            touch = quote["ask" if buying else "bid"]
            size = quote["sell_qty" if buying else "buy_qty"]
            entry.update(session=quote["session"], seq=quote["seq"], touch=touch,
                         adverse_paise_per_share=fill["side"] * (fill["price"] - touch),
                         displayed=size, exceeds_displayed=None if size is None else fill["quantity"] > size)
        else:
            entry.update(comparison="MISSING_OR_AMBIGUOUS")
        comparisons.append(entry)
    check(row == db.one("SELECT * FROM desk_forward WHERE id=?", (key,)), "Account changed", 409)
    return tape.report("PAPER_AUDIT", dict(account=key, venue=state["venue"], ledger=ledger,
        session=session, cursor=row["cursor"], rules=digest(json.loads(row["config"])),
        journal_digest=digest(journal) if journal else None, metrics=portfolio.metrics(book), journal=journal["journal"] if journal else None,
        captures=captures, comparisons=comparisons, routing=False, paper_only=True))
