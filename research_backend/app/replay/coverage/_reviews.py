"""Reconstruct review evidence from each family's own archive."""

from datetime import timedelta, timezone

from ._bundle import check

IST = timezone(timedelta(hours=5, minutes=30))
REVIEWERS = {
    "A": (),
    "B": ("ml",),
    "C": ("ml", "gemma"),
    "D": ("ml", "gemma", "bonsai"),
    "E": ("gemma",),
    "F": ("bonsai",),
}


def identity(record):
    facts = record["facts"]
    return facts["close_ms"], facts["symbol"], facts["side"]


def indexed(rows, *columns):
    result = {}
    for row in rows:
        key = tuple(row[field] for field in columns)
        check(key not in result, "duplicate export key")
        result[key] = row
    return result


def compare(row, **fields):
    for key, value in fields.items():
        check(row[key] == str(value), f"projection mismatch in {key}")


def _vote(record, name):
    vote = record[name]
    check(vote["verdict"] in ("PASS", "SKIP"), "unsupported verdict")
    check(isinstance(vote["reason"], str) and vote["reason"], "missing vote reason")
    check(type(vote["finished_ms"]) is int and vote["finished_ms"] >= record["at"], "premature review")
    return vote


def gate(record, arm):
    """Completion bounds when a decision could be seen. It does not prove delivery."""
    names = REVIEWERS.get(arm, (arm,))
    if not names:
        return "control", "no reviewer", None
    votes = [_vote(record, name) for name in names if name in record]
    if len(votes) != len(names):
        return "missing", "not recorded", None
    lag = max(vote["finished_ms"] for vote in votes) - record["facts"]["close_ms"]
    for vote in votes:
        if vote.get("error") or vote["reason"] in ("INVALID_VOTE", "ENSEMBLE_VOTE_ERROR"):
            return "invalid", vote["reason"], lag
        if vote["verdict"] == "SKIP":
            return "skip", vote["reason"], lag
    return "pass", "all required votes positive", lag


def paired(sessions, rows):
    left = sessions["Original"]["reviews"]
    right = sessions["V3"]["reviews"]
    check(left and left.keys() == right.keys() and len(left) == len(rows), "parent set mismatch")
    check(len({identity(record)[:2] for record in left.values()}) == len(left), "ambiguous parent ordering")
    by_label = indexed(rows, "parent")
    for index, key in enumerate(sorted(left, key=lambda k: identity(left[k])), 1):
        old, new = left[key], right[key]
        close, symbol, side = identity(old)
        check(identity(new) == identity(old) and side in ("BUY", "SELL"), "mismatched parent")
        for record in (old, new):
            check(type(close) is int and close <= record["facts"]["quote_ms"] <= record["at"], "setup chronology")
        a, b = old["facts"], new["facts"]
        diffs = sorted(
            field for field in a.keys() | b.keys() if field not in a or field not in b or a[field] != b[field]
        )
        label = f"P{index:02d}"
        row = by_label[label,]
        clock = (timedelta(milliseconds=close) + IST.utcoffset(None)).seconds // 60
        same_seq = old["seq"] == new["seq"]
        same_moves = old["context"]["changes"] == new["context"]["changes"]
        compare(
            row,
            ist=f"{clock // 60:02d}:{clock % 60:02d}",
            pair=symbol,
            side=side,
            fields=" ".join(diffs) or "equal",
            seq_equal=same_seq,
            context_moves_equal=same_moves,
            quote_delta_ms=b["quote_ms"] - a["quote_ms"],
        )
        deltas = {}
        for name in REVIEWERS["D"]:
            x, y = _vote(old, name), _vote(new, name)
            check((x["verdict"], x["reason"]) == (y["verdict"], y["reason"]), "shared vote mismatch")
            deltas[name] = y["finished_ms"] - x["finished_ms"]
            compare(row, **{name: f"{x['verdict']} {x['reason']}", f"{name}_finish_delta_ms": deltas[name]})
        yield (
            key,
            row,
            dict(
                parent=label,
                close_ms=close,
                facts_equal=not diffs,
                seq_equal=same_seq,
                context_moves_equal=same_moves,
                finish_delta_ms=deltas,
                missing=[],
            ),
        )
