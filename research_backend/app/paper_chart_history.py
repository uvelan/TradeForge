"""Bounded paper receipt timeline. The verified ledger remains the accounting authority."""
import json

from . import event_store, paper_ledger as ledger, paper_session
from .markets.contracts import check, digest
from .markets.stream_integrity import sequence
from .paper_budget import require

DEPTH = 32
LOCKS = ("WIN_LOCK", "LOSS_LOCK", "ATTEMPT_LOCK")


def _run(conn, desk, name):
    """Take the latest contiguous run for this binding, including silent checkpoints."""
    kind = paper_session.PREFIX + name
    order = sequence(conn)
    last = paper_session._read(conn, kind)
    require(last and last["config"]["revision"] == desk["plan"], "PAPER_SCOPE")
    expected = last["receipt"]
    prior_at = last["at"]
    rows = []
    for index, key, at, raw in conn.execute(f"""SELECT {order} AS position_id,id,created,payload FROM desk_report
            WHERE kind=? ORDER BY {order} DESC LIMIT ?""", (kind, DEPTH)):
        body = json.loads(raw)
        receipt = body.pop("receipt")
        require(digest([kind, body]) == receipt == expected and key == digest([kind, body["command"]])
                and body["at"] == at <= prior_at and body["mode"] == "PAPER" and body["order_authority"] is False
                and body["config"]["account"]["portfolio"] == name and body["config"]["goals"]
                and body["config"]["revision"] == desk["plan"]
                and sorted(body["slots"]) == sorted(desk["pools"][name]), "PAPER_EVIDENCE")
        expected, prior_at = body["previous"], at
        rows.append(dict(body, receipt=receipt, index=index, pool=name))
        if body["request"].get("control") in ("ENABLE", "REBIND"):
            break
    require(rows, "MISSING_RUN")
    return rows


def _account(conn, name, rows):
    kind = ledger._record_key(name)
    state, head, revision, _, commands, _ = ledger._load(conn, kind)
    require(head == rows[0]["head"] and revision == rows[0]["revision"], "PAPER_POOL_CHANGED")
    actions = list(commands.values())
    reservations, entries = {}, {}
    for action, data, receipt in actions:
        if action == "RESERVE" and receipt["status"] == "RESERVED":
            reservations[receipt["reservation"]] = (data, receipt)
        if action == "FILL" and data["action"] == "ENTRY" and receipt["status"] == "OPEN":
            # Supervised entries use one fill-or-kill order per reservation.
            require(data["reservation"] not in entries, "MULTIPLE_ENTRIES")
            entries[data["reservation"]] = (data, receipt["revision"])
    for i, row in enumerate(rows):
        n = row["revision"]
        require(1 <= n <= revision and row["head"] == actions[n-1][2]["receipt"], "PAPER_HEAD")
        start = n-len(row["actions"])
        if i+1 < len(rows):
            require(start == rows[i+1]["revision"], "PAPER_GAP")
        for offset, action in enumerate(row["actions"]):
            key = digest([paper_session.PREFIX+name, row["command"], offset])
            expected = (action["action"], action["data"], action["result"])
            require(commands.get(key) == actions[start+offset] == expected, "PAPER_ACTION_CHANGED")
    return dict(state=state, reservations=reservations, entries=entries, head=head, kind=kind)


def account_at(conn, account, cut):
    """Reconstruct historical lots from the verified ledger prefix, never from today's balance."""
    if account["head"] == cut["head"]:
        return account["state"]
    state = None
    order = sequence(conn)
    for pin, raw in conn.execute(f"SELECT id,payload FROM desk_report WHERE kind=? ORDER BY {order} LIMIT ?",
                                 (account["kind"], cut["revision"])):
        event = json.loads(raw)
        state, _ = ledger._effect(state, event["action"], event["data"], event["stamp"], event["evidence"])
    require(state and pin == cut["head"] and digest(state) == event["state_digest"], "PAPER_REPLAY")
    return state


def _notice(conn, key, at, replay, optional=False):
    """At rewind show the immutable enqueue state, never a later device acknowledgement."""
    kind = event_store.PREFIX+"key/"+key
    row = conn.execute("SELECT id,payload FROM desk_report WHERE kind=?", (kind,)).fetchone()
    if optional and not row:
        return None, []
    require(row, "MISSING_EVENT")
    envelope = event_store._read(conn, event_store._verified(row[0], kind, row[1])["seq"])
    event = envelope["event"]
    require(event["key"] == key and event["mode"] == "PAPER" and event["at_ms"] == at, "WRONG_EVENT")
    deliveries = []
    for link in envelope["deliveries"]:
        state = link.get("state")
        if not state:
            if replay:
                state = "QUEUED"
            else:
                job = event_store._trusted_job(conn, link["id"])
                state = job["state"] if job and job["channel"] == link["channel"] else "UNKNOWN"
        deliveries.append(dict(channel=link["channel"], state=state))
    return event, deliveries


def marker(receipt, identity, venue, symbol, at, stage, *, price=None, quantity=None, reason=None,
           event_key=None, deliveries=None, lesson=None, ordinal=0):
    return dict(id=digest(["CHART_V1",receipt,identity,stage,ordinal]), receipt=receipt, identity=identity,
                venue=venue, symbol=symbol, at_ms=at, stage=stage, reason=reason, price=price,
                quantity=quantity, event_key=event_key, deliveries=deliveries or [], lesson=lesson)


def _events(conn, row, account, replay, requested):
    """Project each economic action once, even when a cycle also emitted a context notice."""
    pin, stamp = row["receipt"], row["at"]
    markers, zones, covered = [], {}, set()
    keys = set()

    def add(identity, stage, **fields):
        rule = row["slots"][identity]["definition"]
        markers.append(marker(pin, identity, rule["venue"], rule["symbol"], stamp, stage,
                              ordinal=len(markers), **fields))

    for action in row["actions"]:
        data, result = action["data"], action["result"]
        op, key = action["action"], result["receipt"]
        if op in ("CREATE", "SETTLE"):
            continue
        reservation = data.get("reservation") or result.get("reservation")
        identity = (data["quote"]["identity"] if "quote" in data else
                    account["reservations"][reservation][0]["quote"]["identity"])
        covered.add(identity)
        notice, deliveries = _notice(conn, key, stamp, replay)
        keys.add(key)
        context = row["results"].get(identity, {})
        reason = notice["reason"] or context.get("trigger") or context.get("reason")
        if op == "RESERVE":
            assessment = context.get("assessment")
            if assessment and assessment["ready"]:
                bars = assessment["bars"]
                add(identity, "SETUP", price=bars[-1]["bid"]["close"], lesson="capture.readiness.v1")
                if row["slots"][identity]["definition"]["id"] == "FX_GAP_V1":
                    first, last = bars[0], bars[-1]
                    a, c = first["bid"], last["bid"]
                    low, high = ((a["high"],c["low"]) if context["direction"] == "BUY" else
                                 (c["high"],a["low"]))
                    require(low < high and last["end_ms"] <= stamp, "INVALID_ZONE")
                    zones[identity] = dict(low=low, high=high, start_ms=first["start_ms"], end_ms=last["end_ms"])
                    add(identity, "ZONE", price=low, lesson="indicator.fair_value_gap")
            if "entry" in result:
                add(identity, "PROPOSAL", price=result["entry"], quantity=data["quantity"])
            add(identity, "STOP", price=data["stop"])
            add(identity, "TARGET", price=data["target"])
        filled = op == "FILL" and result["status"] in ("OPEN","REDUCED","CLOSED")
        add(identity, notice["stage"], price=data["price"] if filled else result.get("entry"),
            quantity=data.get("quantity"), reason=reason, event_key=key, deliveries=deliveries, lesson=notice["lesson"])
        if result["status"] in ("CLOSED","CANCELLED","EXPIRED"):
            for stage in LOCKS:
                lock_key = digest([reservation, stage])
                lock, channels = _notice(conn, lock_key, stamp, replay, optional=True)
                if lock:
                    keys.add(lock_key)
                    add(identity, stage, reason=lock["reason"], event_key=lock_key, deliveries=channels,
                        lesson=lock["lesson"])
    for identity, result in row["results"].items():
        key = digest([pin, identity])
        notice, channels = _notice(conn, key, stamp, replay, optional=True)
        if notice:
            keys.add(key)
            if identity not in covered:
                add(identity, result["status"], reason=notice["reason"], event_key=key,
                    deliveries=channels, lesson=notice["lesson"])
            elif key == requested:
                # An inbox context notice (e.g. PAPER_CLOSED) can accompany
                # the ledger event for the same fill. Select that notice on
                # direct navigation without adding an extra fill to the chart.
                match = next((m for m in reversed(markers) if m["identity"] == identity and m["event_key"]
                              and m["stage"] == result["status"]), None)
                require(match, "MISSING_MARKER")
                match.update(event_key=key, deliveries=channels, lesson=notice["lesson"], reason=notice["reason"])
    return markers, zones, keys


def timeline(conn, desk, receipt, event):
    names = desk["pools"]
    require(set(names) <= set(paper_session.SUPERVISED) and sum(map(len,names.values())) <= 4, "PAPER_SCOPE")
    rows, accounts, floor = [], {}, 0
    for name in names:
        tail = _run(conn, desk, name)
        accounts[name] = _account(conn, name, tail)
        rows.extend(tail)
        if tail[-1]["request"].get("control") not in ("ENABLE","REBIND") and tail[-1]["previous"]:
            # The quiet pool can retain a cursor older than the busy pool's
            # entire visible history. It cannot authorize a gap-free delta.
            floor = max(floor, tail[-1]["index"])
    # The storage sequence breaks timestamp ties across pools, restarts and
    # duplicate-only market publications. Never return future slots in a rewind.
    rows.sort(key=lambda r: r["index"])
    replay = bool(receipt or event)
    selected = []
    for row in rows:
        require(not selected or selected[-1]["at"] <= row["at"], "CLOCK_REVERSED")
        markers, zones, keys = _events(conn, row, accounts[row["pool"]], replay, event)
        selected.append(dict(row, markers=markers, zones=zones, resumable=row["index"] >= floor))
        if receipt == row["receipt"] or event in keys:
            break
    else:
        check(not replay, "Paper receipt outside retained chart history", 409)
    return accounts, selected
