from datetime import UTC, datetime
import lzma
import struct

import numpy as np
import pytest

from scripts.midnight_stale_audit import instant, ms, points, read_bi5, verify_window


CASE = dict(day="2026-06-12",confirmed_NY="03:48:00.000",last_quote_NY="03:48:17.872",
            expires_NY="03:48:22.873",next_quote_NY="03:48:28.098",gap_ms="10226")
T = ms(instant(CASE,"last_quote_NY"))
TICKS = np.array([[T,70254,70256],[T+10226,70254,70258]])


def test_price_rounding_only_absorbs_machine_precision():
    assert points(1.3241399999999999)==132414
    with pytest.raises(ValueError):
        points("1.324141")


def test_native_bi5_hour_and_price_sides(tmp_path):
    hour = datetime(2026,6,12,7,tzinfo=UTC)
    path = tmp_path/"test.bi5"
    path.write_bytes(lzma.compress(struct.pack(">IIIff",T-ms(hour),70256,70254,1,2)))
    assert list(read_bi5(path,hour))==[(T,70254,70256)]


def test_interior_update_disproves_gap_even_if_boundary_prices_agree():
    ok=verify_window(TICKS,TICKS,CASE)
    assert ok["identical"] and ok["gap_confirmed"]
    revised=np.insert(TICKS,1,[T+3000,70254,70256],axis=0)
    check=verify_window(TICKS,revised,CASE)
    assert not check["identical"] and not check["gap_confirmed"]
    assert check["native_inside"]==1


def test_bad_timeout_or_incomplete_native_source_is_not_evidence():
    with pytest.raises(ValueError):
        verify_window(TICKS,TICKS,dict(CASE,expires_NY="03:48:22.872"))
    with pytest.raises(ValueError):
        verify_window(TICKS,TICKS[:1],CASE)
