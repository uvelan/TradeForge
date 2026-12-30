"""Validate each reservation's complete native paper command sequence."""
from ._checks import check, clock, identifier, index, integer, stamp

VOTES = {"A": (), "B": ("ml",), "C": ("ml", "gemma"), "D": ("ml", "gemma", "bonsai"),
         "E": ("gemma",), "F": ("bonsai",)}
CANCEL_REASONS = {"PAUSED", "STALE", "FVG_BELOW_SPREAD", "FVG_INVALIDATED", "SPREAD_LIMIT",
                  "ENTRY_CUTOFF", "FLATTEN", "MISSED_FIRST_QUOTE", "TRANSPORT_UNAVAILABLE"}
COMMAND = {"RESERVED": "RESERVE", "OPEN": "FILL", "REJECTED": "FILL", "UNPRICED": "UNPRICE",
           "CLOSED": "FILL", "CANCELLED": "CANCEL"}


def parents(session):
    def key(review):
        facts = review["facts"]
        close = clock(facts["close_ms"])
        check(close <= clock(facts["quote_ms"]) <= clock(review["at"]) <= session["updated_ms"], "review clock")
        check(facts["side"] in ("BUY", "SELL"), "invalid side")
        return identifier(facts["symbol"]), close, facts["side"]

    return index((key(review), identifier(uid)) for uid, review in session["reviews"].items())


def _quote(action):
    quote = action["data"]["quote"]
    observed, received = clock(quote["observed_ms"]), clock(quote["received_ms"])
    check(observed <= received <= action["at"] <= observed + 10_000, "quote clock")
    check(quote["transport"] == "CONNECTED" and 0 < integer(quote["bid"]) <= integer(quote["ask"]), "invalid quote")
    return quote


def _price(quote, direction, slip):
    return quote["ask"] + slip if direction == 1 else quote["bid"] - slip


def _admit(action, session, arm, lookup):
    data, result = action["data"], action["result"]
    quote = _quote(action)
    close, observed = clock(action["close_ms"]), quote["observed_ms"]
    parent = lookup[quote["provider_symbol"], close, data["side"]]
    if session["version"] == 3:
        check(action["setup_id"] == parent, "direct parent mismatch")
        check(action["evidence"]["reservation"] == result["reservation"], "reservation mismatch")
    else:
        check("setup_id" not in action, "unexpected direct link")
    review = session["reviews"][parent]
    check(close <= observed and review["at"] <= action["at"] < close + 60_000, "reservation clock")
    check(action["at"] < clock(data["expires_ms"]), "reservation expiry")
    check(data["registry_id"] == session["config"]["registry_id"], "registry mismatch")
    for name in VOTES.get(arm, (arm,)):
        vote = review[name]
        check(vote["verdict"] == "PASS" and not vote.get("error")
              and vote["reason"] not in ("INVALID_VOTE", "ENSEMBLE_VOTE_ERROR"), "missing approval")
        check(close <= clock(vote["finished_ms"]) <= observed - int(arm not in VOTES), "approval clock")
    # This legacy FX schema represents 1,000 units at scale 100,000, or a cent per point.
    check(integer(data["quantity"]) == 1000, "unsupported quantity")
    slip, fee = integer(data["slippage"]), integer(data["fee_per_side"])
    side = 1 if data["side"] == "BUY" else -1
    entry = _price(quote, side, slip)
    risk = side * (entry - integer(data["stop"])) + slip + 2 * fee
    check(min(slip, fee) >= 0 and integer(result["entry"]) == entry and integer(result["side"]) == side
          and integer(result["risk"]) == risk > 0, "reservation economics")
    return parent


def _fill(action, reserve, entering):
    data, proposal = action["data"], reserve["data"]
    quote, original = _quote(action), proposal["quote"]
    check(all(quote[k] == original[k] for k in ("provider_symbol", "identity", "mapping_version", "provider")),
          "fill instrument mismatch")
    check(data["action"] == ("ENTRY" if entering else "EXIT"), "fill direction")
    direction = reserve["result"]["side"] * (1 if entering else -1)
    check(integer(data["price"]) == _price(quote, direction, proposal["slippage"])
          and integer(data["quantity"]) == proposal["quantity"]
          and integer(data["fee"]) == proposal["fee_per_side"], "fill economics")
    if entering:
        check(reserve["at"] < quote["observed_ms"] and action["at"] < proposal["expires_ms"], "entry clock")
        worse = direction * (data["price"] - reserve["result"]["entry"]) > 0
        check(worse == (action["result"]["status"] == "REJECTED"), "risk result mismatch")
    return data


def _post(result, delta, net, remaining):
    check(integer(result["native_delta"]) == integer(result["cash_delta"]) == delta
          and integer(result["episode_net"]) == net and integer(result["remaining"]) == remaining,
          "fill posting mismatch")


def _close(actions, episode, counter, book_key, recoveries):
    reserve, entry, exit_action = actions[0], actions[1], actions[-1]
    gap = len(actions) == 4
    start, end = _fill(entry, reserve, True), _fill(exit_action, reserve, False)
    opened, closed = start["quote"]["observed_ms"], end["quote"]["observed_ms"]
    check(opened < closed and (not gap or actions[2]["at"] < closed), "exit clock")
    check(clock(episode["opened_ms"]) == opened and clock(episode["closed_ms"]) == closed
          and episode["final_fill"] == end["fill_id"] and episode["native_currency"] == "USD"
          and episode["identity"] == start["quote"]["identity"], "episode mismatch")
    gross = (end["price"] - start["price"]) * reserve["result"]["side"]
    fees = start["fee"] + end["fee"]
    net = gross - fees
    _post(entry["result"], -start["fee"], -start["fee"], start["quantity"])
    _post(exit_action["result"], gross - end["fee"], net, 0)
    check(net == integer(episode["native_net"]) == integer(counter["net"]), "net mismatch")
    check(counter["trigger"] == ("UNRESOLVED" if gap else "STOP"), "exit trigger mismatch")
    if gap:
        recoveries[(*book_key, start["quote"]["provider_symbol"], reserve["data"]["side"],
                    stamp(opened), stamp(closed), stamp(exit_action["at"]), counter["trigger"],
                    start["quantity"], gross, fees, net)] += 1
    return "recovery" if gap else "stop", net, fees


def _commands(book, session):
    groups = {}
    fills = set()
    prev = session["started_ms"]
    for action in book["actions"]:
        check(prev <= clock(action["at"]) <= session["updated_ms"], "action clock")
        prev = action["at"]
        result, data = action["result"], action["data"]
        status = result["status"]
        check(action["action"] == COMMAND[status], "command mismatch")
        if status == "RESERVED":
            rid = identifier(result["reservation"])
            check(rid not in groups, "duplicate reservation")
            groups[rid] = []
        else:
            rid = identifier(data["reservation"])
            check(status == "REJECTED" or result["reservation"] == rid, "reservation mismatch")
        if action["action"] == "FILL":
            fid = identifier(data["fill_id"])
            check(fid not in fills, "duplicate fill")
            fills.add(fid)
        groups[rid].append(action)
    return groups


def replay_book(session, family, folder, arm, lookup, labels, ref, recoveries):
    book = session["books"][arm]
    state = book["state"]
    check(state["mode"] == "PAPER" and state["account"]["currency"] == "USD", "invalid account")
    check(state["positions"] == state["pending"] == {} and state["unsettled"] == []
          and integer(state["risk_held"]) == integer(state["capital_held"]) == 0, "residual exposure")
    episodes = index((ep["reservation"], ep) for ep in state["episodes"])
    counters = index((rid, (identity, counter)) for identity, lane in book["counters"].items()
                     for rid, counter in lane["reservations"].items())
    cancellations = index(((clock(e["at"]), e["symbol"]), e["reason"])
                          for e in book["events"] if e["status"] == "CANCELLED")
    groups = _commands(book, session)
    check(groups.keys() == counters.keys(), "counter mismatch")
    fees = net = closed = 0
    rows = {}
    for rid, actions in groups.items():
        first, last = actions[0], actions[-1]
        parent = _admit(first, session, arm, lookup)
        check(parent not in rows, "duplicate parent reservation")
        identity, counter = counters[rid]
        quote = first["data"]["quote"]
        check(identity == quote["identity"] and clock(counter["started_ms"]) == first["at"]
              and clock(counter["finished_ms"]) == last["at"], "counter linkage")
        states = tuple(a["result"]["status"] for a in actions[1:])
        if states in (("OPEN", "CLOSED"), ("OPEN", "UNPRICED", "CLOSED")):
            outcome, amount, cost = _close(actions, episodes.pop(rid), counter, (folder, arm), recoveries)
            fees += cost
            net += amount
            closed += 1
        else:
            check(counter["net"] is counter["trigger"] is None, "unexpected cancellation posting")
            amount = None
            if states == ("REJECTED", "CANCELLED"):
                _fill(actions[1], first, True)
                check(actions[1]["result"]["reason"] == "RISK_INCREASE" and actions[1]["at"] == last["at"],
                      "invalid refusal")
                outcome = "RISK_INCREASE"
            else:
                check(states == ("CANCELLED",), "invalid command sequence")
                outcome = cancellations.pop((last["at"], quote["provider_symbol"]))
                check(outcome in CANCEL_REASONS, "unknown cancellation")
        rows[parent] = dict(family=family, legacy_id=arm, parent=labels[parent],
                            link="direct" if "setup_id" in first else "inferred", outcome=outcome, net_cents=amount)
    check(not episodes and not cancellations, "unmatched receipt")
    check(net == integer(state["cash"]) - integer(state["account"]["capital"])
          == integer(state["native_net"]["USD"]), "cash mismatch")
    check(ref["matches"] == "True" and tuple(ref[k] for k in RECON_NUMBERS)
          == (closed, closed, net + fees, fees, net, 0, 0, 0, 0), "reconciliation mismatch")
    return dict(family=family, legacy_id=arm, net_cents=net, fills=closed, closed=closed,
                pending=0, open=0, unsettled=0), list(rows.values())


RECON_NUMBERS = "fills closures gross cost net diff open pending unsettled".split()
