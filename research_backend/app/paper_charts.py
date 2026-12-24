"""Read-only projection of active supervised paper books and receipt-pinned chart cuts."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from . import db, paper_budget, paper_chart_demo, paper_chart_history as history, paper_desk, paper_goals
from .markets import eligibility, feature_cache, instrument_registry as registry, paper_quotes, providers, stream_plan, stream_store
from .markets.contracts import check, digest
from .paper_budget import Blocked, require

router = APIRouter(prefix="/paper-charts", route_class=registry.RegistryRoute)
Token = Annotated[str, Query(pattern="^[0-9a-f]{64}$")]
MINUTES = 60


def _quote(conn, control, plan, cut, item, at, replay, cuts):
    """A replay uses the exact publication head. The current view may have newer marks."""
    key = item["identity"]
    pin = cut["slots"][key]["pin"]
    recorded, fallback = cut["at"], not pin
    empty = dict(bars=[], fresh=False, age_ms=None, observed_ms=None, bid=None, ask=None)
    if not pin:
        for prior in reversed(cuts):
            if (prior["pool"] == cut["pool"] and prior["config"]["registry_id"] == cut["config"]["registry_id"]
                    and prior["slots"][key]["pin"]):
                pin, recorded = prior["slots"][key]["pin"], prior["at"]
                break
        else:
            return empty
    stream = pin["stream_id"]
    current = (not replay and not fallback and plan["enabled"]
               and plan["revision"] == pin["revision"] == control["plan"])
    state = stream_store._load(conn, stream)
    if current:
        group = next((g for g in plan["groups"] if g["stream_id"] == stream), None)
        require(group and group["provider"] == item["provider"], "MAPPING_CHANGED")
        status, items, scope = stream_plan.window(conn, plan, group, at)
        current = (status == "OPEN" and scope[0] == cut["config"]["registry_id"]
                   and control["profile"] == plan["profile"] and item in items
                   and state["source_id"] == pin["source_id"] and state["generation"] == pin["generation"])
    view = feature_cache.read(conn, stream, key, at_ms=at if current else recorded,
                              through=None if current else pin["seq"], minutes=MINUTES,
                              checkpoint=None if current else pin["checkpoint"])
    if not current:
        require(all(view[k] == pin[k] for k in ("seq","quote_seq","source_id","generation","cursor",
                                                "checkpoint","published_ms")), "QUOTE_PIN_CHANGED")
    require(view["source_id"] == pin["source_id"] and view["quote_seq"] <= view["seq"]
            and view["observed_ms"] <= view["received_ms"] <= view["published_ms"] <= at, "INVALID_MARK")
    age = at-view["observed_ms"]
    supported = replay and not fallback
    if current and stream_store._active(state, at) and view["checkpoint"] == state["checkpoint"]:
        try:
            raw, _, _ = paper_quotes._raw(conn, state, item, view, None)
            supported = raw["kind"] == "QUOTE" and not raw["late"] and scope[1] <= raw["observed_ms"]
        except Blocked:
            supported = False
    fresh = (supported and age <= eligibility.MAX_AGE_MS and view["last_gap_seq"] < view["quote_seq"]
             and not view["gaps_truncated"] and all(view["observed_ms"] >= (g["end_ms"] or g["received_ms"])
                                                     for g in view["gaps"])
             and view["observed_ms"] <= view["cursor"] <= at
             and any(a <= view["observed_ms"] <= at < b for a,b in item["calendar"]["segments"])
             and all(view[s] % item["tick_size"] == 0 for s in ("bid","ask")))
    bars = []
    for row in view["bars"]:
        if row["source_id"] != pin["source_id"]:
            continue
        values = {side:{k:row[side][k] for k in ("open","high","low","close")} for side in ("bid","ask")}
        if any(v % item["tick_size"] for book in values.values() for v in book.values()):
            continue
        bars.append(dict(**values, **{k:row[k] for k in ("start_ms","end_ms","closed","count","gap")}))
    return dict(fresh=fresh, age_ms=age, bars=bars, **{k:view[k] for k in ("observed_ms","bid","ask")})


def _position(state, account, item, key, mark, at, realized, revision):
    """Project only this reservation's native amounts. Missing exit marks have no valuation."""
    pos = state["positions"].get(key)
    pending = state["pending"].get(key)
    result = dict(quantity=0, entry=None, stop=None, target=None, planned_rr_bps=None, effective_rr_bps=None,
                  open_risk=0, realized=realized, unrealized=0)
    if not key:
        require(not any(v["item"]["identity"] == item["identity"]
                        for group in ("pending","positions") for v in state[group].values()), "LOST_HOLD")
        return result
    require((pos or pending) and (pos or pending)["item"]["identity"] == item["identity"]
            and key in account["reservations"], "UNKNOWN_HOLD")
    proposal, acceptance = account["reservations"][key]
    require(acceptance["revision"] <= revision, "EARLY_RESERVATION")
    result.update(stop=proposal["stop"], target=proposal["target"], entry=acceptance["entry"],
                  planned_rr_bps=acceptance["planned_rr_bps"], effective_rr_bps=acceptance["effective_rr_bps"],
                  open_risk=acceptance["risk"])
    if pos:
        raw, entry_revision = account["entries"][key]
        require(entry_revision <= revision, "EARLY_FILL")
        fill = paper_budget.Fill.model_validate(raw)
        terms = paper_budget.plan(state["account"], item, paper_budget.Proposal.model_validate(proposal),
                                  fill.quote, fill.conversion, at, execution=fill)
        result.update(planned_rr_bps=terms["planned_rr_bps"], effective_rr_bps=terms["effective_rr_bps"])
        result.update(quantity=pos["side"]*pos["quantity"], entry=pos["lots"][0][0], realized=realized+pos["net"])
        if not mark["fresh"] or pos["unpriced"]:
            return dict(result, open_risk=None, unrealized=None)
        exit_mark = mark["bid" if pos["side"] == 1 else "ask"]
        result["unrealized"] = sum(paper_budget.value(item, pos["side"]*(exit_mark-price), qty)
                                   for price, qty in pos["lots"])
        # Reuse the ledger's conservative downside and exit-fee model without mutating the account.
        isolated = dict(account=state["account"], pending={key:pending} if pending else {},
                        positions={key:dict(pos, quote=mark)})
        paper_budget.revalue(isolated, None, at, increasing=False)
        result["open_risk"] = isolated["risk_held"]
    return result


def _lanes(conn, control, accounts, cuts, at, replay):
    plan = None if replay else stream_plan.read(conn)
    latest = {cut["pool"]:cut for cut in cuts}
    lanes = []
    for name, cut in latest.items():
        state = history.account_at(conn, accounts[name], cut)
        config = cut["config"]
        policy = paper_goals.Policy.model_validate(config["goals"])
        register = registry.read(conn, config["registry_id"])
        require(register["created_ms"] <= cut["at"] and state["account"] == config["account"], "SCOPE_CHANGED")
        instruments = {item["identity"]:item for item in register["instruments"]}
        for key, slot in cut["slots"].items():
            item = instruments[key]
            rule = slot["definition"]
            require(rule["symbol"] == item["symbol"] and rule["venue"] == item["venue"]
                    and item["currency"] == state["account"]["currency"], "WRONG_INSTRUMENT")
            result = cut["results"].get(key,{})
            quote = _quote(conn, control, plan, cut, item, at, replay, cuts)
            goals = paper_goals.summary(cut["counters"], policy, item, at)
            counter = cut["counters"].get(key)
            if (counter and goals["session_id"] != counter["session_id"]
                    and not any(a <= at < b for a,b in item["calendar"]["segments"])):
                goals.update(paper_goals._stats([counter]), session_id=counter["session_id"])
            economics = _position(state, accounts[name], item, slot["reservation"], quote, at,
                                  goals["net"], cut["revision"])
            cause = result.get("blocked") or result.get("reason") or result.get("trigger")
            if not slot["reservation"] and goals["reason"]:
                cause = goals["reason"]
            lanes.append(dict(identity=key, venue=item["venue"], symbol=item["symbol"], scale=item["scale"],
                              source=item["provider"], currency=item["currency"], strategy=rule["id"],
                              receipt=cut["receipt"], decision_ms=cut["at"], status=result.get("status","WAITING"),
                              reason=cause, peers=[], shadow=[], **quote, **economics,
                              markers=[m for r in cuts for m in r["markers"] if m["identity"] == key],
                              zones=[r["zones"][key] for r in cuts if key in r["zones"]],
                              **{k:goals[k] for k in ("session_id","wins","attempts","targets","win_target","max_attempts")}))
    require(len(lanes) == len({l["identity"] for l in lanes}) <= 4, "DUPLICATE_LANE")
    return lanes


def _page(mode, state, revision, cuts, lanes, at, after, replay):
    # A binding revision changes the scope of the cursor. A rotated-out or
    # foreign cursor gets a replacement snapshot, never a partial delta.
    cursors = [digest([mode, revision, c["receipt"]]) for c in cuts]
    resume = after is not None and after in cursors and cuts[cursors.index(after)].get("resumable",True)
    start = cursors.index(after)+1 if resume else 0
    return dict(mode=mode, order_authority=False, state="REPLAY" if replay else state,
                view="REPLAY" if replay else "RESUME" if resume else "SNAPSHOT",
                at_ms=at, cursor=cursors[-1] if cursors and not replay else None, lanes=lanes,
                events=[m for r in cuts[start:] for m in r["markers"]])


@router.get("")
def charts(demo: bool = False, after: Token | None = None, receipt: Token | None = None, event: Token | None = None):
    check(sum(x is not None for x in (after, receipt, event)) <= 1, "Choose one chart cursor")
    replay = bool(receipt or event)
    if demo:
        check(not event, "Demo cannot open inbox events")
        rows, lanes = paper_chart_demo.example(receipt)
        return _page("SYNTHETIC", "DEMO", "v1", rows, lanes, rows[-1]["at"], after, replay)
    try:
        with db.transaction() as conn:
            conn.execute("BEGIN")
            control = paper_desk.settings(conn)
            accounts, cuts = history.timeline(conn, control, receipt, event)
            at = cuts[-1]["at"] if replay else providers.now()
            require(all(c["at"] <= at for c in cuts), "REVERSED_CLOCK")
            lanes = _lanes(conn, control, accounts, cuts, at, replay)
            return _page("PAPER", control["state"], control["revision"], cuts, lanes, at, after, replay)
    except (HTTPException, Blocked, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        raise HTTPException(409, "Paper chart evidence changed or is outside the retained window. Reload the snapshot.") from None
