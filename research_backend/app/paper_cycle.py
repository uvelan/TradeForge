"""One clock, one causal cut. Reductions precede fills, which precede new holds."""
from datetime import datetime, time, timedelta

from . import event_store, paper_baselines as rules, paper_goals, paper_orders as orders
from .markets import eligibility, paper_quotes, stream_store
from .markets.contracts import digest
from .paper_budget import Blocked, require


def _permission(book, action, identity, key=None, quantity=0, *, commit=False, quote=None):
    # Only an explicitly scoped writer can install this extra constraint.
    fence = getattr(book, "fence", None)
    if fence is None:
        return None
    args = (action, book.pool_name, identity, key, quantity)
    check = fence
    if quote is not None:
        args += (quote.observed_ms, quote.received_ms, eligibility.MAX_AGE_MS)
        check = fence.authorize_quote
    reason = check(*args)
    if reason is None and commit:
        book.revalidate.append((check, args))
    return reason


def _allowed(book, *args, **kwargs):
    reason = _permission(book, *args, **kwargs)
    if reason is not None:
        raise Blocked(reason)


def _snapshot(book, config, slot, identity):
    pin = slot["pin"]
    kwargs = dict(lookback=slot["definition"]["lookback"], after=pin["seq"] if pin else None,
                  protecting=slot["reservation"] in book.state["positions"])
    args = book.conn, config.revision, identity, book.at
    _allowed(book, "OBSERVE", identity)
    try:
        view = paper_quotes.read(*args, **kwargs)
    except Blocked as error:
        if str(error) not in ("EVENT_OVERFLOW", "OFF_TICK"):
            raise
        _allowed(book, "OBSERVE", identity)
        view = paper_quotes.read(*args, lookback=kwargs["lookback"])
        view["break"] = str(error)
    _allowed(book, "OBSERVE", identity)
    if getattr(book, "fence", None) is not None:
        scope = book.fence.binding
        require((view["pin"]["generation"], view["pin"]["source_id"]) ==
                (scope.generation, scope.source), "SOURCE_CHANGED")
    if view["registry_id"] != config.registry_id:
        position = book.state["positions"].get(slot["reservation"])
        require(position and book.owners is not None and
                view["item"]["mapping_version"] == position["item"]["mapping_version"], "REGISTRY_CHANGED")
        book.exit_items[slot["reservation"]] = view["item"]
        book.exit_registry = view["registry_id"]
        view["break"] = "SESSION_BOUNDARY"
    if book.owners is not None:
        stream = view["pin"]["stream_id"]
        state = stream_store._load(book.conn, stream)
        require(book.owners.get(stream) == (state["owner"], state["generation"]), "WAITING_FOR_OWNER")
    if pin and any(pin[field] != view["pin"][field] for field in ("stream_id", "generation", "source_id")):
        view["break"] = "SOURCE_CHANGED"
    for event in view["events"]:
        if event["kind"] == "GAP" and event["reason"] != "NO_TICKS":
            view["break"] = "GAP"
        elif event["kind"] == "REVISION" or event.get("late"):
            view["break"] = "REVISED"
    row = view["row"]
    if view["quiet"]:
        view["entry_block"] = "NO_TICKS"
    if row["kind"] != "QUOTE" or row.get("late"):
        view["break"] = "REVISED"
    view["end"] = next(b for a,b in view["item"]["calendar"]["segments"] if a <= book.at < b)
    if config.goals and view["item"]["venue"] == "FX":
        now = datetime.fromtimestamp(book.at // 1000, paper_goals.NY)
        boundary = datetime.combine(now.date(), time(17), paper_goals.NY)
        if boundary <= now:
            boundary += timedelta(days=1)
        view["end"] = min(view["end"], int(boundary.timestamp())*1000)
        start = int((boundary - timedelta(days=1)).timestamp())*1000
        if row["observed_ms"] < start or (view["assessment"]["primary"]["last_close_ms"] or 0) <= start:
            view["entry_block"] = "SESSION_WARMUP"
    return view


def _marks(book, views, identity):
    marks = []
    active = book.state["pending"].keys() | book.state["positions"].keys()
    for key in sorted(active):
        slot = book.state["positions"].get(key) or book.state["pending"][key]
        other = slot["item"]["identity"]
        if other != identity:
            require(other in views and "break" not in views[other] and views[other]["quote"] is not None,
                    "UNAVAILABLE_MARK")
            marks.append(views[other]["quote"])
    return marks


def _notify_lock(book, item, key):
    if getattr(book, "diagnostic_only", False):
        return  # isolated comparisons never publish desktop account events
    lock = paper_goals.reason(book.counters, book.goals, item, book.at)
    stages = {"WIN_TARGET_REACHED":"WIN_LOCK","LOSS_LIMIT":"LOSS_LOCK","ATTEMPT_LIMIT":"ATTEMPT_LOCK"}
    if lock in stages:
        stage = stages[lock]
        event_store.emit(book.conn,key=digest([key,stage]),stage=stage,mode="PAPER",at_ms=book.at,
                         severity="INFO" if stage == "WIN_LOCK" else "WARNING",
                         venue=item["venue"],symbol=item["symbol"],reason=lock,lesson="paper.reservations.v1")


def _cancel(book, slot, reason):
    key = slot["reservation"]
    pending = book.state["pending"][key]
    expired = book.at >= pending["proposal"]["expires_ms"]
    if not expired and getattr(book, "fence", None) is not None:
        blocked = _permission(book, "CANCEL", pending["item"]["identity"], key, pending["remaining"], commit=True)
        if blocked is not None:
            # Lost cancellation scope must never turn a refused fill into a later entry.
            slot["cancel_wait"] = reason
            return dict(status="CANCEL_WAIT", reason=reason, blocked=blocked)
    result = book.post("EXPIRE" if expired else "CANCEL", dict(reservation=key))
    slot.pop("cancel_wait", None)
    if book.goals:
        paper_goals.cancel(book.counters, book.goals, pending["item"], book.at, key)
        _notify_lock(book, pending["item"], key)
    slot["reservation"] = None
    slot.pop("entry_gap", None)
    return dict(result, reason=reason)


def _trigger(position, events, target):
    side = position["side"]
    for event in events:
        if event["kind"] != "QUOTE" or event["observed_ms"] < position["opened_ms"]:
            continue
        price = side * event["bid" if side > 0 else "ask"]
        if price <= side * position["stop"]:
            return "STOP"
        if price >= side * target:
            return "TARGET"


def _record_loss(slot, stamp):
    # Escalation starts at the first loss. A recovery quote must clear every later loss too.
    first = slot.get("unpriced_ms", stamp)
    slot["unpriced_ms"] = min(first, stamp)
    slot["last_loss_ms"] = max(slot.get("last_loss_ms", first), stamp)


def _protect(book, config, lane, slot, view, rate, error, flatten):
    key = slot["reservation"]
    position = book.state["positions"][key]
    fence = getattr(book, "fence", None)
    if fence is not None and fence.loss_ms is not None:
        _record_loss(slot, fence.loss_ms)
        slot["exit"] = slot["exit"] or "UNRESOLVED"
    if book.goals and (book.counters[lane.identity]["session_id"] !=
                       paper_goals.session_id(position["item"], book.at)):
        slot["exit"] = slot["exit"] or "SESSION_BOUNDARY"
    if not view:
        slot["exit"] = slot["exit"] or "UNRESOLVED"
        if position["item"]["venue"] == "FX":
            # A reconnect may replay recent history. Preserve the first loss
            # time across polls and restarts without chasing each new quote.
            if "unpriced_ms" not in slot:
                _record_loss(slot, book.at)
        if not position["unpriced"]:
            book.post("UNPRICE", dict(reservation=key))
        return dict(status="UNPRICED", reason=error)
    # An entire outage can fit between two polls. Do not price the exit on its loss boundary.
    if position["item"]["venue"] == "FX":
        for event in view["events"]:
            if event["kind"] == "GAP" and event["reason"] != "NO_TICKS":
                _record_loss(slot, event["received_ms"])
                slot["exit"] = slot["exit"] or "GAP"
    # Never backdate a fill. An intervening touch latches the exit until executable depth returns.
    reason = (slot["exit"] or ("FLATTEN" if flatten else None) or view.get("break")
              or _trigger(position, view["events"], slot["target"])
              or ("TIME" if book.at >= view["end"]-config.close_before_ms else None))
    if not reason:
        return dict(status="HOLD", reason="NO_TICKS") if view["quiet"] else dict(status="HOLD")
    slot["exit"] = reason
    row = view["row"]
    if (view["quiet"] or row["kind"] != "QUOTE" or row.get("late")
            or row["observed_ms"] <= slot.get("last_loss_ms", slot.get("unpriced_ms", -1))
            or row["observed_ms"] <= position["quote"]["observed_ms"]):
        return dict(status="EXIT_WAIT", reason=reason)
    try:
        fill, costs = orders.execution(lane, view, key, position, digest([book.command,key,"exit"]),
                                        rate, used=slot["depth"])
        _allowed(book, "REDUCE", lane.identity, key, fill.quantity, commit=True, quote=fill.quote)
    except Blocked as failure:
        return dict(status="EXIT_WAIT", reason=reason, blocked=str(failure))
    result = book.post("FILL", fill)
    if result["status"] == "CLOSED":
        if book.goals:
            item = position["item"]
            paper_goals.close(book.counters, book.goals, item, book.at, key, result["episode_net"], reason)
            _notify_lock(book, item, key)
        slot.pop("unpriced_ms", None)
        slot.pop("last_loss_ms", None)
        slot.update(reservation=None, exit=None, depth={})
    elif result["status"] == "REDUCED":
        price = row["bid" if position["side"] > 0 else "ask"]
        used = slot["depth"]
        previous = used["quantity"] if used.get("price") == price else 0
        slot["depth"] = dict(price=price, quantity=previous+fill.quantity)
    return dict(result, trigger=reason, costs=costs)


def _entry_view(view, after):
    # _snapshot has already rejected gaps, revisions and out-of-order ticks.
    # Only MT5 supplies an ordered tick history. Sampled books still need a
    # single eligible observation at the current mark.
    eligible = [r for r in view["events"] if r["kind"] == "QUOTE" and r["observed_ms"] >= after]
    if len(eligible) < 2 or view["item"]["provider"] != "MT5":
        return dict(view, events=eligible)
    first = eligible[0]
    quote = view["quote"].model_copy(update={k: first[k] for k in ("observed_ms", "received_ms", "bid", "ask")})
    return dict(view, row=first, quote=quote, events=eligible)


def _entry(book, config, lane, slot, views, rate):
    key = slot["reservation"]
    pending = book.state["pending"][key]
    _allowed(book, "INCREASE", lane.identity, key, pending["remaining"])
    view = views[lane.identity]
    if book.goals:
        require(book.counters[lane.identity]["session_id"] == paper_goals.session_id(view["item"], book.at),
                "SESSION_BOUNDARY")
    ticks = view["events"]
    if not ticks:
        return dict(status="WAIT_QUOTE")
    ordered = view["item"]["provider"] == "MT5"
    require(ticks[-1]["seq"] == view["pin"]["quote_seq"] and
            (ticks[0]["ordinal"] == 0 if ordered else len(ticks) == 1), "MISSED_FIRST_QUOTE")
    if gap := slot.pop("entry_gap", None):
        _check_gap(gap, view["quote"])
    marks = _marks(book, views, lane.identity)
    fill, costs = orders.execution(lane, view, key, pending, digest([book.command,key,"entry"]),
                                   rate, marks=marks)
    _allowed(book, "INCREASE", lane.identity, key, fill.quantity, commit=True, quote=fill.quote)
    result = book.post("FILL", fill)
    if result["status"] == "REJECTED":
        _cancel(book, slot, result["reason"])
    elif result["status"] == "OPEN":
        # The stream pin already covers the suffix. Do not lose a touch
        # between the entry and the last quote of this publication.
        slot["exit"] = _trigger(book.state["positions"][key], ticks[1:], slot["target"])
    return dict(result, costs=costs)


def _gap_setup(assessment, side):
    # The sealed three-bar baseline detects formation only. Its prices, and
    # therefore both boundaries of the retest, are on the bid chart.
    bars = assessment["bars"]
    first, last = bars[0]["bid"], bars[-1]["bid"]
    low, high = ((first["high"], last["low"]) if side == "BUY" else
                 (last["high"], first["low"]))
    require(low < high, "INVALID_ZONE")
    return dict(side=side, low=low, high=high, close_ms=bars[-1]["end_ms"],
                bars=digest(bars), away=last["close"] > high if side == "BUY" else last["close"] < low)


def _distance(gap, bid):
    """Signed distance from the near edge. Negative inside, positive outside."""
    distance = bid - gap["high"] if gap["side"] == "BUY" else gap["low"] - bid
    require(distance >= gap["low"] - gap["high"], "FVG_INVALIDATED")
    return distance


def _check_gap(gap, quote):
    require(gap["high"] - gap["low"] >= quote.ask - quote.bid, "FVG_BELOW_SPREAD")
    return _distance(gap, quote.bid)


def _retested(gap, view):
    quote = view["quote"]
    require(digest(view["assessment"]["bars"]) == gap["bars"], "REVISED")
    distance = _check_gap(gap, quote)
    # Don't infer a pullback from a stationary quote at the formation edge.
    # A breach in the middle of a recorder packet invalidates the setup too.
    for event in view["events"]:
        if event["kind"] != "QUOTE" or event["observed_ms"] < gap["close_ms"]:
            continue
        if _distance(gap, event["bid"]) > 0:
            gap["away"] = True
    if quote.observed_ms < gap["close_ms"]:
        return False
    if distance > 0:
        gap["away"] = True
    return distance < 0 or (distance == 0 and gap["away"])


def _propose(book, config, lane, slot, views, rate):
    _allowed(book, "INCREASE", lane.identity)
    view = views[lane.identity]
    assessment = view["assessment"]
    close = assessment["primary"]["last_close_ms"]
    gap = slot.pop("retest", None)
    if gap and close != gap["close_ms"]:
        gap = None
    reason = None
    if book.goals:
        reason = paper_goals.reason(book.counters, book.goals, view["item"], book.at)
        if reason and (gap or not getattr(book,"evaluation",None) or lane.identity not in book.evaluation["pins"]):
            raise Blocked(reason)
    else:
        require(slot["attempted"] == 0, "ATTEMPT_LIMIT")
    require(slot["definition"] == rules.definition(view["item"]), "DEFINITION_CHANGED")
    if gap:
        direction = gap["side"]
    else:
        if slot["last_close"] == close or close <= book.decisions.get(lane.identity,0):
            return dict(status="WAIT_BAR")
        direction = _formation(book, config, lane, slot, view, reason)
        if not direction:
            return dict(status="NO_SIGNAL", close_ms=close)
        if slot["definition"]["id"] == "FX_GAP_V1":
            gap = _gap_setup(assessment, direction)
    if gap:
        touched = _retested(gap, view)
        # Diagnostic reviewers may only delay or veto a formation. They cannot
        # supply a direction, a price, a fill, or a substitute for the retest.
        waiting = book.review(gap, view) if getattr(book, "diagnostic_only", False) else False
        if waiting or not touched:
            slot["retest"] = gap
            return dict(status="WAIT_REVIEW" if waiting else "WAIT_RETEST",
                        close_ms=close, direction=direction)
    cutoff = view["end"] - config.cutoff_before_ms
    require(book.at + config.latency_ms < cutoff, "ENTRY_CUTOFF")
    proposal = orders.propose(lane, view, direction, min(cutoff, book.at+config.expiry_ms),
                              rate, _marks(book, views, lane.identity))
    _allowed(book, "INCREASE", lane.identity, None, proposal.quantity, commit=True, quote=proposal.quote)
    result = book.post("RESERVE", proposal)
    if result["status"] == "RESERVED":
        if book.goals:
            paper_goals.reserve(book.counters, book.goals, view["item"], book.at, result["reservation"])
        slot.update(reservation=result["reservation"], target=proposal.target, attempted=slot["attempted"]+1)
        if gap:
            slot["entry_gap"] = gap
    return dict(result, close_ms=close, direction=direction, assessment=assessment)


def _formation(book, config, lane, slot, view, reason):
    assessment = view["assessment"]
    close = assessment["primary"]["last_close_ms"]
    if book.owners is not None:
        from .strategy_dispatch import evidence
        batch = book.evaluation
        require(batch,book.failure)
        require(batch["pins"].get(lane.identity) == evidence(view), "EVALUATION_CHANGED")
        decision = batch["decisions"][lane.identity]
        require(decision["cutoff_ms"] == close, "CUTOFF_MISMATCH")
        slot["evaluation"] = dict(decision, policy=batch["policy"], receipt=batch["receipt"],
                                  pin=batch["pins"][lane.identity], calculations=batch["calculations"],
                                  features=batch["features"])
        slot["evaluation"]["lane_receipt"] = digest([lane.identity,slot["evaluation"]])
        direction = decision["side"]
    else:
        direction = rules.signal(view["item"], assessment)
    slot["last_close"] = close
    if book.goals:
        book.decisions[lane.identity] = close
        if reason:
            raise Blocked(reason)
    if book.owners is not None and decision["reason"] not in ("SIGNAL","NO_SIGNAL"):
        raise Blocked(decision["reason"])
    if book.owners is not None and book.goals:
        from . import paper_activation
        slot.pop("entry_filter",None)
        record = paper_activation.apply(book,config,lane,view,direction)
        if record:
            slot["entry_filter"] = record
            require(not record["skipped"],"MOVE_FILTER")
    return direction


def advance(book, config, slots, rate, flatten):
    book.goals = config.goals
    lanes = {lane.identity:lane for lane in config.lanes}
    views, errors = {}, {}
    for identity in sorted(lanes):
        slot = slots[identity]
        try:
            view = _snapshot(book, config, slot, identity)
            # A protection-only pass must not consume a waiting setup's ticks.
            if not (slot.get("retest") and getattr(book, "protect_only", False)):
                slot["pin"] = view["pin"]
            views[identity] = view
        except Blocked as error:
            errors[identity] = str(error)

    return _advance_views(book, config, slots, rate, flatten, views, errors)


def _advance_views(book, config, slots, rate, flatten, views, errors):
    """Apply the same verified snapshot to each isolated comparison book."""
    lanes = {lane.identity: lane for lane in config.lanes}
    results = {}
    pending, new = [], []
    for identity in sorted(lanes):
        slot, view = slots[identity], views.get(identity)
        key = slot["reservation"]
        if not key and getattr(book,"protect_only",False):
            results[identity] = book.previous["results"].get(identity,dict(status="WAITING"))
            continue
        if key in book.state["positions"]:
            results[identity] = _protect(book, config, lanes[identity], slot, view,
                                         rate, errors.get(identity), flatten)
            continue
        reason = "FLATTEN" if flatten else "PAUSED" if book.paused else errors.get(identity)
        if view and not reason:
            reason = view.get("break") or view.get("entry_block")
            if book.at >= view["end"] - config.cutoff_before_ms:
                reason = "ENTRY_CUTOFF"
            elif not view["assessment"]["ready"]:
                reason = view["assessment"]["reasons"][0]
        if key and slot.get("cancel_wait"):
            reason = slot["cancel_wait"]
        if key and book.at >= book.state["pending"][key]["proposal"]["expires_ms"]:
            reason = "EXPIRED"
        if reason:
            slot.pop("retest", None)
            results[identity] = _cancel(book, slot, reason) if key else dict(status="BLOCKED", reason=reason)
        else:
            (pending if key else new).append(identity)

    if getattr(book,"evaluation",None):
        order = {key:index for index,key in enumerate(book.evaluation["order"])}
        new.sort(key=lambda key:(order.get(key,len(order)),key))
    # Freeze all pending entry marks together. Marking a peer at its last
    # tick would advance its ledger clock past its first executable tick.
    entry_views = views.copy()
    for identity in pending:
        order = book.state["pending"][slots[identity]["reservation"]]
        entry_views[identity] = _entry_view(views[identity], order["submitted_ms"] + config.latency_ms)
    for identity in pending + new:
        lane, slot = lanes[identity], slots[identity]
        try:
            require(not any(s["exit"] for s in slots.values()), "EXIT_PENDING")
            require(not any(s.get("cancel_wait") for s in slots.values()), "CANCELLATION_PENDING")
            require(not getattr(book,"stopping",None) or not book.stopping(), "STOPPING")
            if slot["reservation"]:
                results[identity] = _entry(book, config, lane, slot, entry_views, rate)
            else:
                results[identity] = _propose(book, config, lane, slot, views, rate)
        except Blocked as error:
            if slot["reservation"]:
                results[identity] = _cancel(book, slot, str(error))
            else:
                results[identity] = dict(status="BLOCKED", reason=str(error))
    if getattr(book,"study_enabled",False):
        try:
            from .candidate_inputs import collect
            collect(book,config,slots,views,results)
        except Exception:
            # An unavailable study must never roll back exits or new lock accounting.
            book.study_error = "STUDY_SNAPSHOT_UNAVAILABLE"
    return results
