"""Frozen FX replay. This module cannot select a terminal, place orders or open a feed."""

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from .. import crt_peers, london_setup, mt5_session_clock, parity_crt, venue_clock
from ..contracts_v2 import ID, Record
from ..market import symbol_currencies
from ..markets.contracts import digest
from ..parity_crt_cases import Window


class Feed(Record):
    profile: ID
    source: Literal["MT5_SAVED", "DUKASCOPY_SAVED"]
    feed_id: ID
    symbol: ID
    digits: Literal[5]


def currencies(pair: str) -> tuple[str, str]:
    if type(pair) is not str or len(pair) != 6 or pair != pair.upper() or not (legs := symbol_currencies(pair)):
        raise ValueError("Expected a supported FX pair")
    return legs


def orientation(primary: str, peer: str):
    left, right = currencies(primary), currencies(peer)
    if left == right or not set(left).intersection(right):
        raise ValueError("Unrelated or identical peer")
    return "POSITIVE" if left[0] == right[0] or left[1] == right[1] else "INVERSE"


def sessions(utc_seconds: int):
    if type(utc_seconds) is not int or utc_seconds < 0:
        raise ValueError("UTC seconds required")
    now = datetime.fromtimestamp(utc_seconds, UTC)
    local = now.astimezone(ZoneInfo("America/New_York"))
    return dict(
        london=london_setup.session_window(utc_seconds),
        midnight=venue_clock.midnight(now),
        rollover=local.hour == 17 and local.minute == 0,
        weekly=venue_clock.market(None, "FX", now)["state"],
    )


def replay(profile: str, source: Feed, peer: Feed | None, window: Window, ref: str, *, pin: str):
    """Require the caller's independent pin over native UTC ticks, feed identities and exact study."""
    source = Feed.model_validate(source)
    if profile != source.profile or source.symbol != window.symbol or source.symbol not in crt_peers.PEERS:
        raise ValueError("Different native scope")
    if (source.source == "MT5_SAVED") != (source.feed_id in mt5_session_clock.SESSION_ZONES):
        raise ValueError("Wrong or unknown broker clock")
    if peer is not None:
        peer = Feed.model_validate(peer)
        if peer != source.model_copy(update={"symbol": crt_peers.PEERS[source.symbol]}):
            raise ValueError("Expected the original same-feed positive peer")
    if bool(window.peer) != (peer is not None):
        raise ValueError("Missing peer provenance")
    bound = digest([ref, source.model_dump(), peer.model_dump() if peer else None, asdict(window)])
    if bound != pin:
        raise ValueError("Frozen tape or strategy changed")
    result = parity_crt.compare(ref, window, case=bound)
    if result["history"] != result["stream"]:
        raise ValueError("Native replay diverged")
    return result
