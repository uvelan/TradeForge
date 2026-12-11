"""Convert between verified MT5 broker clocks and UTC."""
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import sha256
from zoneinfo import ZoneInfo



# MetaQuotes-Demo uses Eastern European time with European DST transitions.
# Broker clock rules are server-specific. See moderator reply #6 at https://www.mql5.com/en/forum/516958
SESSION_ZONES = {"mt5:MetaQuotes-Demo": ZoneInfo("Europe/Helsinki")}
# The importer hashes the original server feed identity without changing its clock.
SESSION_ZONES.update({"mt5-"+sha256(feed.encode()).hexdigest()[:12]: zone
                      for feed, zone in list(SESSION_ZONES.items())})


def broker_wall_label(utc_time: int, feed_id: str) -> int:
    zone = SESSION_ZONES.get(feed_id)
    if zone is None:
        return utc_time
    wall = datetime.fromtimestamp(utc_time, zone).replace(tzinfo=UTC)
    return int(wall.timestamp())


@lru_cache(maxsize=16384)
def wall_label_candidates(label: int, zone: ZoneInfo) -> tuple[int, ...]:
    wall = datetime.fromtimestamp(label, UTC).replace(tzinfo=None)
    candidates = {int(wall.replace(tzinfo=zone, fold=fold).timestamp()) for fold in (0, 1)}
    return tuple(sorted(t for t in candidates if datetime.fromtimestamp(t, zone).replace(tzinfo=None) == wall))


def wall_label_utc(label: int, zone: ZoneInfo) -> int | None:
    valid = wall_label_candidates(label, zone)
    return valid[0] if len(valid) == 1 else None


def session_utc_open(label: int, step: int, zone: ZoneInfo) -> int | None:
    start = wall_label_utc(label, zone)
    # A DST jump or repeated hour can make a native OHLC interval indeterminate.
    if start is None or wall_label_utc(label + step, zone) != start + step:
        return None
    return start


def live_session_candles(candles: list[dict], timeframe: str, provenance: dict) -> dict:
    from .market import FRAME_MIN
    zone = SESSION_ZONES.get(provenance.get("feed_id"))
    if zone is None or timeframe not in FRAME_MIN:
        return {"candles": candles}
    step = FRAME_MIN[timeframe] * 60
    return {"session_clock_zone": zone.key, "candles": [
        {**bar, "session_utc_open": session_utc_open(bar["time"], step, zone)} for bar in candles]}


def received_by(native_receipt, capture_utc, feed_id):
    zone = SESSION_ZONES.get(feed_id)
    if zone is None:
        return native_receipt <= capture_utc
    candidates = wall_label_candidates(native_receipt, zone)
    if candidates:
        # A repeated label must have elapsed on both sides of the clock change.
        return candidates[-1] <= capture_utc
    return native_receipt <= broker_wall_label(capture_utc, feed_id)


def replay_position_utc(pane, native):
    """Project an actual position from the immutable replay clock, including a terminal slot."""
    if native not in pane.get("replay_cutoffs", []):
        return None
    zone = SESSION_ZONES.get(pane.get("feed_id"))
    return wall_label_utc(native, zone) if zone is not None else None


def archived_availability(bar, timeframe, provenance):
    """Interpret the replay's explicit availability, or its modeled close, on the pinned feed clock."""
    from .indicator_coverage import replay_availability
    from .market import FRAME_MIN
    zone = SESSION_ZONES.get(provenance.get("feed_id"))
    step = FRAME_MIN[timeframe]*60
    if zone is None or session_utc_open(bar["time"],step,zone) is None:
        return None
    receipt = replay_availability(bar,step)
    if type(receipt) is not int or receipt < bar["time"] + step or not bar.get("closed", True):
        return None
    return wall_label_utc(receipt,zone)
