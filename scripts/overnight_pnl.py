"""Read-only USD marks for the overnight dashboard and CLI."""

from research_backend.app.markets.eligibility import MAX_AGE_MS
from research_backend.app.paper_budget import value


def marked_row(arm, book, views, now):
    """Bids for longs, asks for shorts. Entry fees and reductions are already in pos.net."""

    state = book["state"]
    realized = sum(e["native_net"] for e in state["episodes"])
    positions = []
    for pos in state["positions"].values():
        item, side = pos["item"], pos["side"]
        view = views.get(item["identity"])
        q = view["quote"] if view else None
        row = dict(symbol=item["symbol"], side="BUY" if side == 1 else "SELL",
                   units=pos["quantity"], lots=pos["lots"], opened_ms=pos["opened_ms"],
                   mark=None, mark_ms=None, floating_cents=None)
        if (q and not pos["unpriced"] and item["currency"] == "USD"
                and view["registry_id"] == pos["registry_id"]
                and 0 <= now-q.observed_ms <= MAX_AGE_MS
                and q.observed_ms >= max(pos["opened_ms"], pos["quote"]["observed_ms"])):
            mark = q.bid if side == 1 else q.ask
            delta = sum(value(item, side*(mark-price), qty) for price, qty in pos["lots"])
            row.update(mark=mark, mark_ms=q.observed_ms, floating_cents=pos["net"]+delta)
        positions.append(row)
    amounts = [p["floating_cents"] for p in positions]
    floating = None if None in amounts or state["unsettled"] else sum(amounts)
    oldest = min((p["mark_ms"] for p in positions), default=None) if floating is not None else None
    return dict(arm=arm, mark_ms=oldest, attempts=sum(a["result"]["status"] == "RESERVED" for a in book["actions"]),
                open=len(positions), pending=len(state["pending"]), closed=len(state["episodes"]),
                realized_cents=realized, floating_cents=floating, positions=positions,
                total_cents=None if floating is None else realized+floating)
