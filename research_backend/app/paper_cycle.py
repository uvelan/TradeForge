"""One clock, one causal cut. Reductions precede fills, which precede new holds."""
from datetime import datetime, time, timedelta

from . import event_store, paper_baselines as rules, paper_goals, paper_orders as orders
from .markets import paper_quotes, stream_store
from .markets.contracts import digest
from .paper_budget import Blocked, require


def _snapshot(book, config, slot, identity):
    pin = slot["pin"]
    kwargs = dict(lookback=slot["definition"]["lookback"], after=pin["seq"] if pin else None)
    args = book.conn, config.revision, identity, book.at
    try:
        view = paper_quotes.read(*args, **kwargs)
    except Blocked as error:
        if str(error) not in ("EVENT_OVERFLOW", "OFF_TICK"):
            raise
        view = paper_quotes.read(*args, lookback=kwargs["lookback"])
        view["break"] = str(error)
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
        if view["quote"].observed_ms < start or (view["assessment"]["primary"]["last_close_ms"] or 0) <= start:
            view["entry_block"] = "SESSION_WARMUP"
    return view


def _marks(book, views, identity):
    marks = []
    active = book.state["pending"].keys() | book.state["positions"].keys()
    for key in sorted(active):
        slot = book.state["positions"].get(key) or book.state["pending"][key]
        other = slot["item"]["identity"]
        if other != identity:
            require(other in views and "break" not in views[other], "UNAVAILABLE_MARK")
            marks.append(views[other]["quote"])
    return marks


def _notify_lock(book, item, key):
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
    result = book.post("EXPIRE" if expired else "CANCEL", dict(reservation=key))
    if book.goals:
        paper_goals.cancel(book.counters, book.goals, pending["item"], book.at, key)
        _notify_lock(book, pending["item"], key)
    slot["reservation"] = None
    return dict(result, reason=reason)


def _trigger(position, view, target):
    side = position["side"]
    for event in view["events"]:
        if event["kind"] != "QUOTE" or event["observed_ms"] < position["opened_ms"]:
            continue
        price = side * event["bid" if side > 0 else "ask"]
        if price <= side * position["stop"]:
            return "STOP"
        if price >= side * target:
            return "TARGET"


def _protect(book, config, lane, slot, view, rate, error, flatten):
    key = slot["reservation"]
    position = book.state["positions"][key]
    if book.goals and (book.counters[lane.identity]["session_id"] !=
                       paper_goals.session_id(position["item"], book.at)):
        slot["exit"] = slot["exit"] or "SESSION_BOUNDARY"
    if not view:
        slot["exit"] = slot["exit"] or "UNRESOLVED"
        if not position["unpriced"]:
            book.post("UNPRICE", dict(reservation=key))
        return dict(status="UNPRICED", reason=error)
    # Never backdate a fill. An intervening touch latches the exit until executable depth returns.
    reason = (slot["exit"] or ("FLATTEN" if flatten else None) or view.get("break")
              or _trigger(position, view, slot["target"])
              or ("TIME" if book.at >= view["end"]-config.close_before_ms else None))
    if not reason:
        return dict(status="HOLD")
    slot["exit"] = reason
    row = view["row"]
    if (row["kind"] != "QUOTE" or row.get("late")
            or row["observed_ms"] <= position["quote"]["observed_ms"]):
        return dict(status="EXIT_WAIT", reason=reason)
    try:
        fill, costs = orders.execution(lane, view, key, position, digest([book.command,key,"exit"]),
                                        rate, used=slot["depth"])
    except Blocked as failure:
        return dict(status="EXIT_WAIT", reason=reason, blocked=str(failure))
    result = book.post("FILL", fill)
    if result["status"] == "CLOSED":
        if book.goals:
            item = position["item"]
            paper_goals.close(book.counters, book.goals, item, book.at, key, result["episode_net"], reason)
            _notify_lock(book, item, key)
        slot.update(reservation=None, exit=None, depth={})
    elif result["status"] == "REDUCED":
        price = row["bid" if position["side"] > 0 else "ask"]
        used = slot["depth"]
        previous = used["quantity"] if used.get("price") == price else 0
        slot["depth"] = dict(price=price, quantity=previous+fill.quantity)
    return dict(result, trigger=reason, costs=costs)


def _entry(book, config, lane, slot, views, rate):
    key = slot["reservation"]
    pending = book.state["pending"][key]
    view = views[lane.identity]
    if book.goals:
        require(book.counters[lane.identity]["session_id"] == paper_goals.session_id(view["item"], book.at),
                "SESSION_BOUNDARY")
    after = pending["submitted_ms"] + config.latency_ms
    eligible = [r for r in view["events"] if r["kind"] == "QUOTE" and r["observed_ms"] >= after]
    if not eligible:
        return dict(status="WAIT_QUOTE")
    # A later mark cannot replace an earlier eligible price in a batch.
    require(len(eligible) == 1 and eligible[0]["seq"] == view["row"]["seq"], "MISSED_FIRST_QUOTE")
    marks = _marks(book, views, lane.identity)
    fill, costs = orders.execution(lane, view, key, pending, digest([book.command,key,"entry"]),
                                   rate, marks=marks)
    result = book.post("FILL", fill)
    if result["status"] == "REJECTED":
        _cancel(book, slot, result["reason"])
    return dict(result, costs=costs)


def _propose(book, config, lane, slot, views, rate):
    view = views[lane.identity]
    assessment = view["assessment"]
    if book.goals:
        reason = paper_goals.reason(book.counters, book.goals, view["item"], book.at)
        if reason and (not getattr(book,"evaluation",None) or lane.identity not in book.evaluation["pins"]):
            raise Blocked(reason)
    else:
        require(slot["attempted"] == 0, "ATTEMPT_LIMIT")
    require(slot["definition"] == rules.definition(view["item"]), "DEFINITION_CHANGED")
    close = assessment["primary"]["last_close_ms"]
    if slot["last_close"] == close or close <= book.decisions.get(lane.identity,0):
        return dict(status="WAIT_BAR")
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
    if not direction:
        return dict(status="NO_SIGNAL", close_ms=close)
    cutoff = view["end"] - config.cutoff_before_ms
    require(book.at + config.latency_ms < cutoff, "ENTRY_CUTOFF")
    proposal = orders.propose(lane, view, direction, min(cutoff, book.at+config.expiry_ms),
                              rate, _marks(book, views, lane.identity))
    result = book.post("RESERVE", proposal)
    if result["status"] == "RESERVED":
        if book.goals:
            paper_goals.reserve(book.counters, book.goals, view["item"], book.at, result["reservation"])
        slot.update(reservation=result["reservation"], target=proposal.target, attempted=slot["attempted"]+1)
    return dict(result, close_ms=close, direction=direction, assessment=assessment)


def advance(book, config, slots, rate, flatten):
    book.goals = config.goals
    lanes = {lane.identity:lane for lane in config.lanes}
    views, errors, results = {}, {}, {}
    for identity in sorted(lanes):
        slot = slots[identity]
        try:
            view = _snapshot(book, config, slot, identity)
            slot["pin"] = view["pin"]
            views[identity] = view
        except Blocked as error:
            errors[identity] = str(error)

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
        if key and book.at >= book.state["pending"][key]["proposal"]["expires_ms"]:
            reason = "EXPIRED"
        if reason:
            results[identity] = _cancel(book, slot, reason) if key else dict(status="BLOCKED", reason=reason)
        else:
            (pending if key else new).append(identity)

    if getattr(book,"evaluation",None):
        order = {key:index for index,key in enumerate(book.evaluation["order"])}
        new.sort(key=lambda key:(order.get(key,len(order)),key))
    for identity in pending + new:
        lane, slot = lanes[identity], slots[identity]
        try:
            require(not any(s["exit"] for s in slots.values()), "EXIT_PENDING")
            require(not getattr(book,"stopping",None) or not book.stopping(), "STOPPING")
            fn = _entry if slot["reservation"] else _propose
            results[identity] = fn(book, config, lane, slot, views, rate)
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
