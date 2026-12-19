"""Small immutable teaching inputs attached only to supervised paper receipts."""
from . import paper_goals, strategy_dispatch
from .markets.contracts import digest


def sample(view, lane, config):
    item = view["item"]
    cut = strategy_dispatch.freeze(view)
    close = cut["assessment"]["primary"]["last_close_ms"]
    # Interchangeable Indian listings of the same ISIN must share a validation fold.
    market = "FX" if item["venue"]=="FX" else "INDIA"
    key = item["symbol"] if market=="FX" else item["isin"]
    parent = digest(["M1_V1",market,key,close])
    return dict(parent=parent,market=market,cut=cut,stream=view["pin"],registry=view["registry_id"],
                symbol=item["symbol"],scale=item["scale"],issuer=key,
                session=paper_goals.session_id(item,cut["assessment"]["at_ms"]),end_ms=view["end"],
                bid=view["quote"].bid,ask=view["quote"].ask,mapping=item["mapping_version"],
                min_rr_bps=config.account.min_rr_bps,lane=lane.model_dump(),latency_ms=config.latency_ms,
                expiry_ms=config.expiry_ms,cutoff_before_ms=config.cutoff_before_ms,
                close_before_ms=config.close_before_ms)


def collect(book,config,slots,views,results):
    """Copy one ready bar, even under a goal lock. Never call an evaluator or change a decision."""
    if not getattr(book,"study_enabled",False):
        return
    # Occupancy at the start of the review, including positions that exit in this cycle.
    # The ranker can never reassign an instrument or release a paper hold.
    occupied = []
    for active,previous in book.previous["slots"].items():
        if previous["reservation"]:
            item = views.get(active,{}).get("item")
            occupied.append(dict(identity=active,issuer=(item.get("isin") or item["symbol"]) if item else active,
                                 group="USD" if previous["definition"]["venue"]=="FX" else "INDIA"))
    for lane in config.lanes:
        key = lane.identity
        view = views.get(key)
        slot = slots[key]
        if not view or not view["assessment"]["ready"] or view.get("break") or view.get("entry_block"):
            continue
        close = view["assessment"]["primary"]["last_close_ms"]
        if close <= (slot.get("study_close") or 0):
            continue
        decision = results[key]
        if decision.get("reason") in ("EVALUATION_CHANGED","EXIT_PENDING","EVALUATOR_UNAVAILABLE","STOPPING"):
            # No verdict consumed. A later tick can still reserve on this same bar.
            continue
        record = sample(view,lane,config)
        from .shadow_plan import freeze
        record["shadow"] = freeze(record,view["item"],lane)
        record["occupied"] = occupied
        record["review_ms"] = book.at-book.at%60000
        record["max_slots"] = len(config.lanes)
        evaluation = slot.get("evaluation") or {}
        record.update(status=decision["status"],reason=decision.get("reason") or decision.get("blocked"),
                      reservation=slot["reservation"] if decision["status"]=="RESERVED" else None,
                      evaluation=evaluation.get("lane_receipt") if evaluation.get("cutoff_ms")==close and
                      evaluation.get("pin")==record["cut"]["pin"] else None)
        book.study[key] = record
        slot["study_close"] = close
    reserved = {s["parent"] for s in book.study.values() if s["reservation"]}
    for record in book.study.values():
        record["parent_reserved"] = record["parent"] in reserved
