"""Controlled EURUSD gap and retest. Exercise the real tick transaction."""

from research_backend.app import db, tick_capture, tick_history
from research_backend.app import quote_recording as rec

BASE = 1577959200000
BARS = [(99, 100, 97, 99)] * 8 + [
    (100, 108, 100, 108),
    (106, 110, 105, 109),
    (105, 106, 103, 104),
    (104, 105, 103, 104),
]


def begin(bars=BARS, symbols=("EURUSD",), base=BASE):
    config = rec.RecordingConfig(mode="TICKS", symbols=list(symbols), minutes=len(bars))
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        key = rec.claim_locked(conn, config, None, base)
        conn.execute("UPDATE quote_recordings SET heartbeat_ms=? WHERE id=?", (rec.now_ms(), key))
    return key


def append(key, bars=BARS, symbols=("EURUSD",), feed="fixture-only"):
    for prices in bars:
        window = tick_capture.next_window(key, rec.now_ms())
        rows = []
        for i, price in enumerate(prices):
            for symbol in symbols:
                stamp, bid = window.cursor + i, price / 100
                rows.append(
                    tick_history.Tick(symbol, stamp, stamp, stamp + 1, 0, bid, bid + 0.0002, 0.0, 0, 0.0, 6)
                )
        tick_capture.commit(window, feed, rows)
        tick_capture.commit(tick_capture.next_window(key, rec.now_ms()), feed, [])


def seed():
    key = begin()
    append(key)
    return {"id": key}
