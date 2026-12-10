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
    event.update(clock_domain="MT5_BROKER_LABEL", confirmed_at_utc=instant(close),
                 confirmation_bar_time=close-step if close is not None else None,
                 available_at=instant(close),
                 observed_at_utc=event.get("observed_at_utc") or event.get("alert_recorded_at")
                                 or event.get("watch_published_at") or observed,
                 chart_times_utc={str(t): instant(t) for t in sorted(labels - {None})})
    return event


def chronological_time(label, payload):
    """SQL expression for native lifecycle transitions. Correction timestamps are already UTC."""
    def prop(path):
        return f"json_extract({payload}, '$.{path}')"
    return f"""CASE WHEN {prop('provenance.authority')}='VERIFIED_MT5_CAPTURE' THEN
      COALESCE(CASE WHEN {prop('provenance.primary.source')}='MT5' AND {prop('provenance.comparison.source')}='MT5'
        THEN smt_paired_instant({label}, {prop('provenance.primary.feed_id')}, {prop('provenance.comparison.feed_id')}) END,
        {prop('observed_at_utc')}, {prop('alert_recorded_at')}, {prop('watch_published_at')})
      ELSE {label} END"""


def transition_instant(event):
    transition = event["transitions"][-1]
    if event.get("provenance", {}).get("authority") != "VERIFIED_MT5_CAPTURE" or transition["status"] == "SMT_SOURCE_CORRECTED":
        return transition["time"]
    projection = project_clock(dict(event))
    return projection["chart_times_utc"].get(str(transition["time"])) or projection["observed_at_utc"]
