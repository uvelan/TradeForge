from dataclasses import asdict, replace
from datetime import datetime

import pytest
from pydantic import ValidationError

from research_backend.app import forex_workspace as fx
from research_backend.app import mt5_session_clock, parity_crt
from research_backend.app import parity_crt_cases as tapes
from research_backend.app.markets.contracts import digest


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("missing", [False, True])
def test_original_frozen_smt_receipts_and_missing_peer(native, missing):
    feed = next(x for x in mt5_session_clock.SESSION_ZONES if x.startswith("mt5-")) if native else "archive"
    primary = fx.Feed(
        profile="fx", source="MT5_SAVED" if native else "DUKASCOPY_SAVED", feed_id=feed, symbol="EURUSD", digits=5
    )
    peer = primary.model_copy(update={"symbol": "GBPUSD"}) if not missing else None
    tape = tapes.parent(missing=missing)
    ref = "crt/phase3"
    pin = digest([ref, primary.model_dump(), peer.model_dump() if peer else None, asdict(tape)])
    receipt = fx.replay("fx", primary, peer, tape, ref, pin=pin)
    assert receipt == parity_crt.compare(ref, tape, case=pin)
    assert receipt["history"]["reason"] == ("PEER_GAP" if missing else "TARGET")
    for replacement in (
        primary.model_copy(update={"profile": "india"}),
        primary.model_copy(update={"source": "OANDA_PRACTICE"}),
    ):
        with pytest.raises((ValueError, ValidationError)):
            fx.replay("fx", replacement, peer, tape, ref, pin=pin)
    with pytest.raises(ValueError):
        fx.replay("fx", primary, peer, replace(tape, quotes=tape.quotes[1:]), ref, pin=pin)
    if peer:
        with pytest.raises(ValueError):
            fx.replay("fx", primary, peer.model_copy(update={"feed_id": "other"}), tape, ref, pin=pin)


def test_native_reference_grid_and_explicit_orientation():
    results = parity_crt.verify()
    assert (
        digest([row["inputs"] for row in results]) == "743a82f31111577fafbe4baf6f73058bd7964d322d88e2f4491b9bed9d4abdf5"
    )
    assert all(row["history"] == row["stream"] for row in results)
    assert fx.orientation("EURUSD", "GBPUSD") == "POSITIVE"
    assert fx.orientation("EURUSD", "USDJPY") == "INVERSE"
    with pytest.raises(ValueError):
        fx.orientation("EURUSD", "AUDJPY")


def test_dst_weekend_and_new_york_rollover():
    def clock(instant):
        return fx.sessions(int(datetime.fromisoformat(instant).timestamp()))

    assert clock("2026-03-08T20:59:59Z")["weekly"] == "CLOSED"
    assert clock("2026-03-08T21:00:00Z")["weekly"] == "OPEN"
    assert clock("2026-03-08T21:00:00Z")["rollover"]
    assert clock("2026-03-09T09:04:59Z")["midnight"][0] == "2026-03-06"
    assert clock("2026-03-09T09:05:00Z")["midnight"][0] == "2026-03-09"
    for day, hour in (("2026-03-27", 10), ("2026-03-30", 9)):
        assert clock(day + "T12:00:00Z")["london"][0] == int(
            datetime.fromisoformat(f"{day}T{hour:02}:00:00Z").timestamp()
        )
