"""Read-side clock projection. Native SMT evidence and its identity remain immutable."""
from .mt5_session_clock import SESSION_ZONES, wall_label_utc


def paired_instant(label, left, right):
    zone = SESSION_ZONES.get(left) if left == right else None
    return wall_label_utc(label, zone) if zone is not None and label is not None else None


def project_clock(event, provenance=None, observed=None):
    provenance = provenance or event.get("provenance", {})
    if provenance.get("authority") != "VERIFIED_MT5_CAPTURE":
        return event
    left, right = (provenance.get(side, {}) for side in ("primary", "comparison"))
    def instant(label):
        if left.get("source") == right.get("source") == "MT5":
            return paired_instant(label, left.get("feed_id"), right.get("feed_id"))
    labels = {event.get("confirmed_at")}
    labels.update(t["time"] for t in event["transitions"] if t["status"] != "SMT_SOURCE_CORRECTED")
    for side in ("primary", "comparison"):
        for pivot in event[side].values():
            labels.update((pivot["time"], pivot["confirmed_at"]))
    from .market import FRAME_MIN
    step = FRAME_MIN[provenance["timeframe"]] * 60
    close = event.get("confirmed_at")
    known = transition_instant(event, provenance, observed)
    event.update(knowledge_available_at_utc=known, clock_domain="MT5_BROKER_LABEL", confirmed_at_utc=instant(close),
                 confirmation_bar_time=close-step if close is not None else None,
                 available_at=instant(close),
                 observed_at_utc=(event["source_correction"]["observed_at"] if event.get("source_correction")
                                  else event.get("observed_at_utc", observed) or
                                  (event.get("alert_recorded_at") if event.get("status") == "SMT_CONFIRMED" else None)
                                  or event.get("watch_published_at")),
                 chart_times_utc={str(t): instant(t) for t in sorted(labels - {None})})
    return event


def chronological_time(label, payload, *, market_only=False):
    """SQL expression for native lifecycle transitions. Correction timestamps are already UTC."""
    def prop(path):
        return f"json_extract({payload}, '$.{path}')"
    if market_only:
        return f"""CASE WHEN {prop('provenance.authority')}='VERIFIED_MT5_CAPTURE' THEN
            CASE WHEN {prop('provenance.primary.source')}='MT5' AND {prop('provenance.comparison.source')}='MT5'
            THEN smt_paired_instant({label}, {prop('provenance.primary.feed_id')}, {prop('provenance.comparison.feed_id')}) END
            ELSE {label} END"""
    return f"""CASE WHEN {prop('provenance.authority')}='VERIFIED_MT5_CAPTURE' THEN
      COALESCE(CASE WHEN {prop('provenance.primary.source')}='MT5' AND {prop('provenance.comparison.source')}='MT5'
        THEN smt_paired_instant({label}, {prop('provenance.primary.feed_id')}, {prop('provenance.comparison.feed_id')}) END,
        {prop('observed_at_utc')}, {prop('alert_recorded_at')}, {prop('watch_published_at')})
      ELSE {label} END"""


def knowledge_time(status, observed, alert, published, corrected, market_time):
    """First provable knowledge of this revision. A correction has its own receipt."""
    if status == "SMT_SOURCE_CORRECTED":
        if corrected is None:
            return None
        observed = max(corrected, observed or 0)
    elif observed is None and status == "SMT_CONFIRMED":
        observed = alert
    if observed is None:
        observed = published
    if observed is None:
        return None
    return max(t for t in (observed, published, market_time) if t is not None)


def transition_instant(event, provenance=None, observed=None):
    transition = event["transitions"][-1]
    source = provenance or event.get("provenance", {})
    if source.get("authority") != "VERIFIED_MT5_CAPTURE":
        return transition["time"]
    status = transition["status"]
    left, right = (source.get(side, {}) for side in ("primary", "comparison"))
    market = None
    if status != "SMT_SOURCE_CORRECTED" and left.get("source") == right.get("source") == "MT5":
        market = paired_instant(transition["time"], left.get("feed_id"), right.get("feed_id"))
    return knowledge_time(status, event.get("observed_at_utc", observed), event.get("alert_recorded_at"),
                          event.get("watch_published_at"), (event.get("source_correction") or {}).get("observed_at"), market)


def evidence_time_sql():
    # Use small scalar fields so SQLite never sends a stored candle array into Python.
    return """CASE WHEN json_extract(payload,'$.provenance.authority')='VERIFIED_MT5_CAPTURE'
        THEN smt_knowledge_time(status, json_extract(payload,'$.observed_at_utc'),
             json_extract(payload,'$.alert_recorded_at'), json_extract(payload,'$.watch_published_at'),
             json_extract(payload,'$.source_correction.observed_at'), event_time)
        ELSE event_time END"""


def historical_payload(alias):
    """A legacy confirmation can be attested by its matching immutable alert, never another revision."""
    p = f"{alias}.payload"
    return f"""CASE WHEN {alias}.status='SMT_CONFIRMED'
        AND json_extract({p},'$.provenance.authority')='VERIFIED_MT5_CAPTURE'
        AND json_extract({p},'$.observed_at_utc') IS NULL AND json_extract({p},'$.alert_recorded_at') IS NULL
        THEN json_patch({p},COALESCE((SELECT json_object('alert_recorded_at',json_extract(a.payload,'$.alert_recorded_at'))
          FROM smt_alerts a WHERE a.event_key={alias}.event_key AND a.scope_key={alias}.scope_key
          AND a.event_time={alias}.event_time AND json_extract(a.payload,'$.status')='SMT_CONFIRMED'), '{{}}'))
        ELSE {p} END"""
