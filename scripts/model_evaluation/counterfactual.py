"""Matched opportunity and sequential views. A detached veto can only remove entries."""

from research_backend.app.contracts_v2 import ID, Record, Stamp


class Opportunity(Record):
    origin: ID
    at: Stamp
    eligible: bool
    release: Stamp
    net_minor: int | None


def compare(rows, veto):
    rows = tuple(map(Opportunity.model_validate, rows))
    keys = {row.origin for row in rows}
    if not rows or len(keys) != len(rows) or not set(veto) <= keys:
        raise ValueError("Inconsistent origin set")
    incumbent, challenger = {}, {}
    incumbent_until = challenger_until = 0
    last = -1
    for row in rows:
        if row.at <= last or row.release <= row.at:
            raise ValueError("Ambiguous ordering")
        last = row.at
        for view, until in ((incumbent, incumbent_until), (challenger, challenger_until)):
            if not row.eligible:
                reason = "blocked"
            elif row.at < until:
                reason = "occupied"
            elif view is challenger and row.origin in veto:
                reason = "veto"
            else:
                reason = "unpriced" if row.net_minor is None else "accepted"
                end = row.release if row.net_minor is not None else 2**63
                if view is incumbent:
                    incumbent_until = end
                else:
                    challenger_until = end
            view[row.origin] = reason
    return dict(
        population=len(rows), prefilter=sum(row.eligible for row in rows), incumbent=incumbent, challenger=challenger
    )
