"""Internal paper account API. No HTTP endpoints, broker dispatch or legacy balance updates."""
from copy import deepcopy
from datetime import date
import json
import sqlite3

from fastapi import HTTPException
from pydantic import TypeAdapter

from . import db
from .markets import eligibility, instrument_registry as registry, providers
from .markets.contracts import canonical, digest
from .paper_budget import (
    Account, Blocked, Conversion, Fill, Name, Proposal, convert, executable, plan, require, revalue, value,
)

KIND = "PAPER_POOL_V1/"
DAY_MS = 86_400_000
_identifier = TypeAdapter(Name)
_key = TypeAdapter(registry.Key)


def _initial(account, stamp):
    return dict(mode="PAPER", account=account, cash=account["capital"], peak=account["capital"],
                day_open=account["capital"], day=stamp // DAY_MS, risk_held=0, capital_held=0,
                pending={}, positions={}, episodes=[], unsettled=[], native_net={"USD": 0, "INR": 0})


def _slot(state, key):
    return state["positions"].get(key) or state["pending"].get(key)


def _ordered(quote, prior, reason):
    require(quote.observed_ms >= prior["observed_ms"] and quote.received_ms >= prior["received_ms"], reason)
    if quote.observed_ms == prior["observed_ms"]:
        require((quote.bid, quote.ask) == (prior["bid"], prior["ask"]), "AMBIGUOUS_BOOK")


def _authority(conn, state, req, stamp):
    """Pin mutable registry/calendar checks inside the writer transaction, before any risk increase."""
    identity = req.quote.identity
    if isinstance(req, Proposal):
        saved = registry.read(conn, req.registry_id)
        item = next((r for r in saved["instruments"] if r["identity"] == identity), None)
        require(item, "UNKNOWN_IDENTITY")
    else:
        pending = state["pending"].get(req.reservation)
        require(pending, "NOT_PENDING")
        item = pending["item"]
        require(identity == item["identity"], "MAPPING_CHANGED")
        saved = registry.read(conn, pending["registry_id"])
    active = state["pending"].keys() | state["positions"].keys()
    marks = {q.identity: q for q in req.marks}
    require(len(marks) == len(req.marks) and identity not in marks, "DUPLICATE_MARK")
    checks = [(item, req.quote, saved)]
    for key in sorted(active):
        slot = _slot(state, key)
        require(not slot.get("unpriced"), "UNPRICED")
        if isinstance(req, Fill) and key == req.reservation:
            continue
        require(slot["item"]["identity"] != identity, "INSTRUMENT_BUSY")
        quote = marks.pop(slot["item"]["identity"], None) or eligibility.Quote.model_validate(slot["quote"])
        _ordered(quote, slot["quote"], "LATE_MARK")
        checks.append((slot["item"], quote, registry.read(conn, slot["registry_id"])))
    require(not marks, "UNKNOWN_MARK")
    for entry, quote, receipt in checks:
        day = receipt["day"]
        current = registry.current_id(conn, day) == receipt["id"]
        declaration = registry.Declaration.model_validate(
            {k: entry[k] for k in registry.Declaration.model_fields})
        effective = registry.snapshot(conn, declaration, date.fromisoformat(day))
        result = eligibility.evaluate(entry, quote, stamp, receipt["created_ms"], current, effective["digest"])
        if result["reasons"]:
            raise Blocked(result["reasons"][0])
    return {"item": item}


def _reserve(state, req, stamp, item, reservation):
    segment = next(((a, b) for a, b in item["calendar"]["segments"] if a <= stamp < b), None)
    require(segment and stamp < req.expires_ms <= segment[1], "INVALID_EXPIRY")
    terms = plan(state["account"], item, req, req.quote, req.conversion, stamp)
    state["pending"][reservation] = dict(
        item=item, registry_id=req.registry_id, submitted_ms=stamp, quote=req.quote.model_dump(),
        remaining=req.quantity, fee_remaining=req.fee_per_side, fee_per_side=req.fee_per_side,
        paid_entry_base=0,
        slippage=req.slippage, stop=req.stop, proposal=req.model_dump(), **terms)
    return dict(status="RESERVED", reservation=reservation, **terms)


def _post(state, currency, amount, req, stamp):
    state["native_net"][currency] += amount
    try:
        paid = convert(amount, currency, state["account"]["currency"], req.conversion, stamp)
    except Blocked:
        # A completed protective reduction is never undone by missing FX evidence.
        if req.action != "EXIT":
            raise
        state["unsettled"].append(dict(fill_id=req.fill_id, currency=currency, amount=amount))
        return None
    state["cash"] += paid
    state["peak"] = max(state["peak"], state["cash"])
    return paid


def _entry(state, req, stamp, order):
    proposal = Proposal.model_validate(order["proposal"])
    require(stamp < proposal.expires_ms, "EXPIRED")
    require(req.quote.observed_ms > order["submitted_ms"], "SAME_BATCH")
    require(req.quantity <= order["remaining"], "OVERFILL")
    require(req.fee <= order["fee_remaining"], "ENTRY_FEE_LIMIT")
    current = plan(state["account"], order["item"], proposal, req.quote, req.conversion, stamp)
    require(current["risk"] <= order["risk"], "RISK_INCREASE")
    plan(state["account"], order["item"], proposal, req.quote, req.conversion, stamp, execution=req)
    # Every separate debit rounds outwards. Include fees already paid at their original rates,
    # the actual new charge, the estimated exit and what the unfilled remainder still needs.
    def debit(n):
        return -convert(-n, order["item"]["currency"], state["account"]["currency"], req.conversion, stamp)

    remainder = order["remaining"] - req.quantity
    lots = state["positions"].get(req.reservation, {}).get("lots", [])
    projected = lots + [[req.price, req.quantity], [order["entry"], remainder]]
    loss = sum(value(order["item"], order["side"] * (price-order["stop"]) + order["slippage"], qty)
               for price, qty in projected)
    order["paid_entry_base"] += debit(req.fee)
    reserved_fees = debit(order["fee_remaining"]-req.fee) if remainder else 0
    require(order["paid_entry_base"] + reserved_fees + debit(loss + order["fee_per_side"])
            <= order["risk"], "RISK_INCREASE")
    if req.reservation not in state["positions"]:
        state["positions"][req.reservation] = dict(
            item=order["item"], registry_id=order["registry_id"], side=order["side"],
            slippage=order["slippage"], stop=order["stop"], fee_per_side=order["fee_per_side"],
            lots=[], quantity=0, opened_ms=req.quote.observed_ms, net=0, unpriced=False)
    position = state["positions"][req.reservation]
    position["lots"].append([req.price, req.quantity])
    position["quantity"] += req.quantity
    order["remaining"] -= req.quantity
    order["quote"] = req.quote.model_dump()
    order["fee_remaining"] -= req.fee
    if not order["remaining"]:
        del state["pending"][req.reservation]
    return position, 0


def _reduce(state, req, pos):
    require(req.quantity <= pos["quantity"], "REVERSAL_UNSUPPORTED")
    require(req.quote.observed_ms > pos["opened_ms"], "SAME_BATCH")
    # A reduction cancels any unfilled entry remainder before releasing capacity.
    state["pending"].pop(req.reservation, None)
    gross = 0
    remaining = req.quantity
    while remaining:
        price, size = pos["lots"][0]
        n = min(remaining, size)
        gross += value(pos["item"], pos["side"] * (req.price - price), n)
        remaining -= n
        if n == size:
            pos["lots"].pop(0)
        else:
            pos["lots"][0][1] -= n
    pos["quantity"] -= req.quantity
    return pos, gross


def _fill(state, req, stamp, *, exit_segments=None):
    key = req.reservation
    entry = req.action == "ENTRY"
    slot = state["pending"].get(key) if entry else state["positions"].get(key)
    require(slot, "NOT_PENDING" if entry else "NO_POSITION")
    item, quote = slot["item"], req.quote
    require(all(getattr(quote, k) == item[k] for k in
                ("identity", "mapping_version", "provider_symbol", "provider")), "MAPPING_CHANGED")
    require(quote.transport == "CONNECTED" and 0 < quote.bid <= quote.ask
            and not (quote.bid % item["tick_size"] or quote.ask % item["tick_size"]), "INVALID_BOOK")
    require(quote.observed_ms <= quote.received_ms <= stamp and
            quote.received_ms - quote.observed_ms <= eligibility.MAX_AGE_MS, "INVALID_CLOCK")
    require(stamp - quote.observed_ms <= eligibility.MAX_AGE_MS, "STALE")
    hours = exit_segments if exit_segments and not entry else item["calendar"]["segments"]
    require(any(a <= quote.observed_ms <= stamp < b for a, b in hours),
            "OUTSIDE_SESSION")
    prior = _slot(state, key)["quote"]
    _ordered(quote, prior, "OUT_OF_ORDER_FILL")
    require(req.quantity % item["quantity_step"] == 0 and
            (item["venue"] != "FX" or req.quantity % 1000 == 0), "QUANTITY_STEP")
    direction = slot["side"] if entry else -slot["side"]
    require(req.price == executable(quote, direction, slot["slippage"]), "PRICE_MISMATCH")
    if entry:
        pos, gross = _entry(state, req, stamp, slot)
    else:
        pos, gross = _reduce(state, req, slot)
    pos["quote"] = quote.model_dump()
    delta = gross - req.fee
    pos["net"] += delta
    cash_delta = _post(state, item["currency"], delta, req, stamp)
    status = "OPEN" if entry else "REDUCED"
    if not pos["quantity"]:
        state["positions"].pop(key)
        status = "CLOSED"
        state["episodes"].append(dict(
            reservation=key, identity=item["identity"], session=item["calendar"]["session_id"],
            opened_ms=pos["opened_ms"], closed_ms=quote.observed_ms, native_currency=item["currency"],
            native_net=pos["net"], final_fill=req.fill_id))
    return dict(status=status, reservation=key, native_delta=delta, cash_delta=cash_delta,
                remaining=pos["quantity"], episode_net=pos["net"])


def _transition(state, action, data, stamp, evidence):
    """Replay uses stored facts exclusively. Failed commands change no positions or cash."""
    if action == "CREATE":
        return _initial(data, stamp), {"status": "CREATED"}
    if "blocked" in evidence:
        raise Blocked(evidence["blocked"])
    state = deepcopy(state)
    if not state["positions"] and not state["pending"]:
        if "risk_session" in evidence:
            if state.get("risk_session") != evidence["risk_session"]:
                state.update(risk_session=evidence["risk_session"], day_open=state["cash"])
        elif stamp // DAY_MS > state["day"]:
            state.update(day=stamp // DAY_MS, day_open=state["cash"])
    rate = None
    increasing = action == "RESERVE" or (action == "FILL" and data["action"] == "ENTRY")
    if action in ("FILL", "RESERVE"):
        req = (Fill if action == "FILL" else Proposal).model_validate(data)
        rate = req.conversion
        if increasing:
            for q in req.marks:
                for book in (state["positions"], state["pending"]):
                    for pos in book.values():
                        if pos["item"]["identity"] == q.identity:
                            pos["quote"] = q.model_dump()
        if action == "RESERVE":
            outcome = _reserve(state, req, stamp, evidence["item"], evidence["reservation"])
        else:
            outcome = _fill(state, req, stamp, exit_segments=evidence.get("exit_segments"))
    elif action == "SETTLE":
        rate = Conversion.model_validate(data)
        require(state["unsettled"], "NOTHING_TO_SETTLE")
        delta = sum(convert(d["amount"], d["currency"], state["account"]["currency"], rate, stamp)
                    for d in state["unsettled"])
        state["unsettled"].clear()
        state["cash"] += delta
        state["peak"] = max(state["peak"], state["cash"])
        outcome = dict(status="SETTLED", cash_delta=delta)
    else:
        key = data["reservation"]
        if action == "UNPRICE":
            require(key in state["positions"], "NO_POSITION")
            state["positions"][key]["unpriced"] = True
        else:
            require(key in state["pending"], "NOT_PENDING")
            if action == "EXPIRE":
                require(stamp >= state["pending"][key]["proposal"]["expires_ms"], "NOT_EXPIRED")
        state["pending"].pop(key, None)
        outcome = dict(status={"UNPRICE": "UNPRICED", "CANCEL": "CANCELLED", "EXPIRE": "EXPIRED"}[action],
                       reservation=key)
    try:
        revalue(state, rate, stamp, increasing=increasing)
    except Blocked:
        if increasing:
            raise
        # Unknown valuation is explicit. Do not infer free capital from a missing mark.
        state.update(capital_held=None, risk_held=None)
    return state, outcome


def _effect(state, action, data, stamp, evidence):
    try:
        return _transition(state, action, data, stamp, evidence)
    except Blocked as exc:
        return state, dict(status="REJECTED", reason=str(exc))


def _record_key(portfolio):
    return KIND + _identifier.validate_python(portfolio, strict=True)


def _receipt(event, pin):
    return dict(event["outcome"], revision=event["revision"], receipt=pin,
                mode="PAPER", order_authority=False, lesson_id="paper.reservations.v1",
                explanation="docs/PAPER_LEDGER.md#reading-a-receipt")


def _load(conn, kind):
    """Replay the account chain and check each projected balance against its digest."""
    sequence = "rowid" if isinstance(conn, sqlite3.Connection) else "_tf_rowid"
    rows = conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {sequence}", (kind,))
    state, previous, revision, stamp = None, None, 0, -1
    commands, fills = {}, {}
    for pin, raw in rows:
        event = json.loads(raw)
        revision += 1
        if (digest([kind, event]) != pin or event["previous"] != previous or event["revision"] != revision
                or (event["action"] == "CREATE") != (revision == 1) or event["stamp"] < stamp):
            raise ValueError("Broken paper account chain")
        stamp = event["stamp"]
        state, outcome = _effect(state, event["action"], event["data"], stamp, event["evidence"])
        if outcome != event["outcome"] or digest(state) != event["state_digest"]:
            raise ValueError("Paper replay mismatch")
        previous = pin
        receipt = _receipt(event, pin)
        command = event["command"]
        if command in commands:
            raise ValueError("Repeated command")
        commands[command] = (event["action"], event["data"], receipt)
        if event["action"] == "FILL":
            fill_id = event["data"]["fill_id"]
            if fill_id in fills:
                raise ValueError("Repeated fill")
            fills[fill_id] = commands[command]
    head = conn.execute("SELECT payload FROM desk_policy WHERE key=?", (kind,)).fetchone()
    if (head[0] if head else None) != previous:
        raise ValueError("Missing or inconsistent paper account head")
    return state, previous, revision, stamp, commands, fills


def _append(conn, kind, command, action, data, stamp, evidence, state, previous, revision, *, project=False):
    updated, outcome = _effect(state, action, data, stamp, evidence)
    event = dict(command=command, action=action, data=data, stamp=stamp, evidence=evidence,
                 previous=previous, revision=revision+1, state_digest=digest(updated), outcome=outcome)
    pin = digest([kind, event])
    conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)", (pin, kind, stamp, canonical(event)))
    conn.execute("INSERT OR REPLACE INTO desk_policy VALUES(?,?)", (kind, pin))
    from .event_transitions import paper
    paper(conn, state, updated, event, pin)
    if project:
        return updated, _receipt(event, pin)
    return _receipt(event, pin)


def _retry(conn, kind, command, action, data, commands, fills):
    """Bind a retried fill's alternate command ID without appending a second economic event."""
    original = commands.get(command)
    alias = "PAPER_ALIAS_V1/" + digest([kind, command])
    if not original:
        row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (alias,)).fetchone()
        if row:
            proof = json.loads(row[1])
            original = fills.get(proof["fill_id"])
            if (digest([alias, proof]) != row[0] or not original
                    or original[2]["receipt"] != proof["receipt"]):
                raise ValueError("Broken paper command alias")
        elif action == "FILL" and data["fill_id"] in fills:
            original = fills[data["fill_id"]]
            if (action, data) == original[:2]:
                proof = dict(fill_id=data["fill_id"], receipt=original[2]["receipt"])
                conn.execute("INSERT INTO desk_report VALUES(?,?,?,?)",
                             (digest([alias, proof]), alias, providers.now(), canonical(proof)))
    if original:
        if (action, data) != original[:2]:
            raise ValueError("Conflicting paper command or fill")
        return original[2]


def _submit(portfolio, command, action, request):
    kind = _record_key(portfolio)
    if action != "CREATE":
        _identifier.validate_python(command, strict=True)
    # Internal adapters can construct or copy Pydantic objects without validation.
    model = {"CREATE": Account, "RESERVE": Proposal, "FILL": Fill, "SETTLE": Conversion}.get(action)
    if model:
        request = model.model_validate(request.model_dump())
    data = request.model_dump() if model else request
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = "PAPER_RUN_V1/" + portfolio
        if (conn.execute("SELECT 1 FROM desk_policy WHERE key=?", (run,)).fetchone()
                or conn.execute("SELECT 1 FROM desk_report WHERE kind=? LIMIT 1", (run,)).fetchone()):
            raise ValueError("Account belongs to a paper session")
        state, previous, revision, last_ms, commands, fills = _load(conn, kind)
        receipt = _retry(conn, kind, command, action, data, commands, fills)
        if receipt:
            return receipt
        if state is None and action != "CREATE":
            raise ValueError("Unknown paper account")
        stamp = providers.now()
        if stamp < last_ms:
            raise ValueError("Paper clock moved backwards")
        evidence = {}
        if action == "RESERVE" or (action == "FILL" and request.action == "ENTRY"):
            try:
                evidence = _authority(conn, state, request, stamp)
                evidence["reservation"] = digest([kind, command])
            except Blocked as exc:
                evidence = {"blocked": str(exc)}
            except HTTPException:
                evidence = {"blocked": "UNVERIFIED_REGISTRY"}
        return _append(conn, kind, command, action, data, stamp, evidence, state, previous, revision)


def create(account: Account):
    return _submit(account.portfolio, "@create", "CREATE", account)


def reserve(portfolio, command, proposal: Proposal):
    return _submit(portfolio, command, "RESERVE", proposal)


def fill(portfolio, command, execution: Fill):
    return _submit(portfolio, command, "FILL", execution)


def cancel(portfolio, command, reservation):
    return _submit(portfolio, command, "CANCEL", {"reservation": _key.validate_python(reservation)})


def expire(portfolio, command, reservation):
    return _submit(portfolio, command, "EXPIRE", {"reservation": _key.validate_python(reservation)})


def unprice(portfolio, command, reservation):
    return _submit(portfolio, command, "UNPRICE", {"reservation": _key.validate_python(reservation)})


def settle(portfolio, command, conversion: Conversion):
    return _submit(portfolio, command, "SETTLE", conversion)


def audit(portfolio):
    with db.transaction() as conn:
        conn.execute("BEGIN")
        state, head, revision, stamp, _, _ = _load(conn, _record_key(portfolio))
    if state is None:
        raise ValueError("Unknown paper account")
    return dict(state, revision=revision, head=head, as_of_ms=stamp, order_authority=False)


def snapshot(portfolio):
    # This first version favors verified replay over a mutable cached projection.
    return audit(portfolio)
