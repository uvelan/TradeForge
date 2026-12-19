"""Causal, single-instrument counterfactuals. No ledger, execution or I/O.

The caller freezes the plan before the entry window and verifies the original
instrument mapping, session, generation, stream integrity and prefix completeness.
Supply every occurrence for that identity after after_seq, including gaps and
corrections, in stream sequence order. Other instruments can account for sequence
holes. Attach the actual block published_ms. Omission means the source certifies
immediate publication at received_ms. Never substitute a later market snapshot.

Times are UTC milliseconds. Prices, round-trip cost and outcomes are integers
in the instrument's quote scale per unit. Spread is already in the bid and ask.
Results cannot be summed as portfolio P&L or treated as actual fills.
"""
import re

MAX_INT = 2**53 - 1
MAX_PRICE = 10**12
MAX_AGE_MS = 10_000


class _Uncertain(Exception):
    """A fixed evidence code only. Never pass through provider text."""


def _require(ok, code):
    if not ok:
        raise _Uncertain(code)


def _integer(value, low=0, high=MAX_INT):
    return type(value) is int and low <= value <= high


def _token(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _terms(plan, at):
    _require(type(plan) is dict and _token(plan.get("identity")), "INVALID_PLAN")
    p = dict(tick_size=1, queue_ahead=0, max_age_ms=MAX_AGE_MS, after_seq=0,slip=0,min_rr_bps=0,
             source_id=None, close_ms=None, max_spread=None)
    p.update(plan)
    _require(p.get("venue") in ("FX", "NSE", "BSE"), "UNSUPPORTED_VENUE")
    _require(p.get("side") in ("BUY", "SELL"), "UNSUPPORTED_SIDE")
    _require(_integer(p.get("quantity"), 1) and _integer(p["queue_ahead"])
             and p["quantity"] + p["queue_ahead"] <= MAX_INT, "INVALID_SIZE")
    _require(p["venue"] != "FX" or p["queue_ahead"] == 0, "UNSUPPORTED_QUEUE")
    _require(_integer(p.get("cost"), 0, MAX_INT-MAX_PRICE), "INVALID_COST")
    _require(_integer(p["slip"],0,p["cost"]//2) and _integer(p["min_rr_bps"],0,1_000_000),"INVALID_COST")
    _require(_integer(p["tick_size"], 1, MAX_PRICE) and all(
        _integer(p.get(k), 1, MAX_PRICE) and p[k] % p["tick_size"] == 0 for k in ("stop", "target")),
        "INVALID_LEVELS")
    direction = 1 if p["side"] == "BUY" else -1
    _require((p["target"]-p["stop"])*direction > 0, "INVALID_LEVELS")
    _require(p["max_spread"] is None or _integer(p["max_spread"], 0, MAX_PRICE), "INVALID_SPREAD")
    _require(p["source_id"] is None or _token(p["source_id"]), "INVALID_SOURCE")
    _require(_integer(p["after_seq"]), "INVALID_CURSOR")
    _require(_integer(at) and _integer(p["max_age_ms"], 1, MAX_AGE_MS)
             and all(_integer(p.get(k)) for k in ("decision_ms","latency_ms","expires_ms","deadline_ms")),
             "INVALID_CLOCK")
    earliest = p["decision_ms"] + p["latency_ms"]
    _require(p["decision_ms"] < earliest < p["expires_ms"] < p["deadline_ms"], "INVALID_WINDOW")
    close = p["close_ms"]
    _require(close is None or _integer(close, p["expires_ms"], p["deadline_ms"]-1), "INVALID_WINDOW")
    _require(at >= p["decision_ms"], "DECISION_NOT_KNOWN")
    return p, direction, earliest


def _visible(p, quotes, cutoff):
    """Consume a verified prefix. Never sort rows or inspect a future book."""
    _require(type(quotes) in (list, tuple), "INVALID_HISTORY")
    seq = p["after_seq"]
    source = p["source_id"]
    previous = ordinal = None
    received = published = quiet_end = 0
    packet = []
    for row in quotes:
        _require(type(row) is dict, "INVALID_QUOTE")
        receipt = row.get("received_ms")
        known = row.get("published_ms", receipt)
        _require(_integer(known), "INVALID_CLOCK")
        if known > cutoff:
            break
        if known > published and packet:
            # Validate the entire publication before exposing a possible
            # terminal fill. A gap or correction in this batch is known too.
            yield from packet
            packet = []
        _require(row.get("identity") == p["identity"], "IDENTITY_MISMATCH")
        _require(_integer(row.get("seq"), seq+1), "INVALID_SEQUENCE")
        seq = row["seq"]
        _require(_integer(receipt, received, known) and known >= published, "INVALID_CLOCK")
        received, published = receipt, known
        kind = row.get("kind")
        _require(kind != "REVISION", "REVISED")
        _require(row.get("late", False) is False, "LATE")
        if kind == "GAP":
            # An MT5 poll with a certified empty time range is evidence of
            # silence. Missing transport or an unbounded gap is not.
            _require(row.get("reason") == "NO_TICKS" and p["venue"] == "FX"
                     and _token(row.get("source_id")) and row.get("bid") is row.get("ask") is None
                     and _integer(row.get("start_ms")) and _integer(row.get("end_ms"), row["start_ms"]+1, receipt),
                     "GAP")
            _require(row.get("observed_ms") == row["start_ms"]
                     and (previous is None or row["start_ms"] > previous), "CONFLICTING_COVERAGE")
            quiet_end = max(quiet_end, row["end_ms"])
        else:
            _require(kind == "QUOTE", "INVALID_QUOTE")
        bound = row.get("source_id")
        if source is None and previous is None:
            source = bound
        _require(bound == source and (source is None or _token(source)), "SOURCE_CHANGED")
        if kind == "GAP":
            packet.append((row, known))
            continue
        obs, order = row.get("observed_ms"), row.get("ordinal")
        _require(_integer(obs, 0, receipt), "INVALID_CLOCK")
        _require(obs >= quiet_end, "CONFLICTING_COVERAGE")
        _require(order is None or _integer(order), "INVALID_ORDINAL")
        if previous is not None:
            _require(obs > previous or (obs == previous and ordinal is not None
                     and order is not None and order > ordinal), "UNCERTAIN_ORDER")
        previous, ordinal = obs, order
        bid, ask = row.get("bid"), row.get("ask")
        _require(_integer(bid, 1, MAX_PRICE) and _integer(ask, bid, MAX_PRICE), "INVALID_BOOK")
        _require(bid % p["tick_size"] == ask % p["tick_size"] == 0, "OFF_TICK")
        _require(known - obs <= p["max_age_ms"], "STALE")
        packet.append((row, known))
    yield from packet


def _depth(p, row, direction):
    if p["venue"] == "FX":
        return True
    depth = row.get("sell_qty" if direction == 1 else "buy_qty")
    _require(_integer(depth), "DEPTH_UNKNOWN")
    return depth >= p["quantity"] + p["queue_ahead"]


def _walk(p, side, earliest, quotes, at, evidence):
    expiry, deadline = p["expires_ms"], p["deadline_ms"]
    stop, target = side*p["stop"], side*p["target"]
    trigger = None
    quiet_until = earliest
    for row, known in _visible(p, quotes, min(at, deadline)):
        if row["kind"] == "GAP":
            if row["start_ms"] <= quiet_until:
                quiet_until = max(quiet_until, row["end_ms"])
            continue
        observed = row["observed_ms"]
        if observed < earliest:
            continue
        entry, mark = (row["ask"], row["bid"]) if side == 1 else (row["bid"], row["ask"])
        if evidence["entry"] is None:
            # The first opportunity is final. Do not shop for a narrower
            # spread, an affordable price or more depth on a later quote.
            if known >= expiry:
                if observed >= expiry and quiet_until < expiry:
                    return "UNKNOWN", "MISSING_QUOTES"
                return "FILL_FAILURE", "ENTRY_EXPIRED"
            if p["max_spread"] is not None and row["ask"]-row["bid"] > p["max_spread"]:
                return "FILL_FAILURE", "SPREAD_LIMIT"
            if not stop < side*mark <= side*entry or side*entry+p["slip"]>=target:
                return "FILL_FAILURE", "LEVELS_CROSSED"
            risk = side*entry-stop+p["cost"]
            gain = target-side*entry-p["cost"]
            if p["min_rr_bps"] and (gain<=0 or gain*10000<risk*p["min_rr_bps"]):
                return "FILL_FAILURE","AFTER_COST_RR"
            if not _depth(p, row, side):
                return "FILL_FAILURE", "INSUFFICIENT_DEPTH"
            evidence.update(entry=entry, entry_ms=known, entry_seq=row["seq"],
                            mae=abs(entry-mark), mfe=0)
            continue

        # A batch can contain observations from before entry became known.
        # Do not award a historical barrier touch as an executable exit.
        _require(observed >= evidence["entry_ms"], "ENTRY_ORDER_UNKNOWN")
        gross = side*(mark-evidence["entry"])
        evidence["mae"] = max(evidence["mae"], -gross)
        evidence["mfe"] = max(evidence["mfe"], gross)
        if trigger is None:
            if side*mark <= stop:
                trigger = "STOP"
            elif side*mark >= target:
                trigger = "TARGET"
            elif p["close_ms"] is not None and observed >= p["close_ms"]:
                trigger = "TIME"
        if trigger and _depth(p, row, -side):
            # A barrier initiates the exit. It never guarantees its own price.
            net = gross-p["cost"]
            evidence.update(exit=mark, exit_ms=known, exit_seq=row["seq"], net=net)
            status = "MISSED_WINNER" if net > 0 else "AVOIDED_LOSS" if net < 0 else "BREAKEVEN"
            return status, trigger

    if evidence["entry"] is None:
        if at < earliest:
            return "PENDING", "WAIT_LATENCY"
        if at < expiry:
            return "PENDING", "WAIT_QUOTE"
        if quiet_until >= expiry:
            return "FILL_FAILURE", "ENTRY_EXPIRED"
        return "UNKNOWN", "MISSING_QUOTES"
    if at >= deadline:
        return "UNKNOWN", "EXIT_DEPTH" if trigger else "UNRESOLVED_HOLDING"
    return "PENDING", "WAIT_DEPTH" if trigger else "WAIT_EXIT"


def resolve(plan, quotes, *, at_ms):
    """Reconstruct one frozen hypothetical order at the supplied evidence cutoff.

    Required terms are identity, venue, side, quantity, decision_ms, latency_ms,
    expires_ms, deadline_ms, stop, target and cost. Entry is the first quote
    observed at or after decision plus latency and known strictly before expiry.
    The optional close_ms initiates a time exit. The inclusive deadline_ms ends
    evidence, never forces a sale. Supply after_seq, source_id, tick_size,
    max_spread, max_age_ms and queue_ahead whenever pinned by the capture.

    Cash requires full opposing depth plus queue priority for each fill. The
    exit trigger persists until sufficient depth appears. No partial quantities
    are aggregated. FX assumes declared size available. MAE and MFE are positive
    magnitudes on gross liquidation marks including opening spread. Net deducts
    the declared round-trip cost once. Entry/exit clocks are publication times.
    """
    evidence = dict(entry=None, exit=None, entry_ms=None, exit_ms=None, entry_seq=None,
                    exit_seq=None, net=None, mae=None, mfe=None, order_authority=False)
    try:
        terms, direction, earliest = _terms(plan, at_ms)
        status, reason = _walk(terms, direction, earliest, quotes, at_ms, evidence)
    except _Uncertain as exc:
        status, reason = "UNKNOWN", str(exc)
    return dict(status=status, reason=reason, **evidence)
