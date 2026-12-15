"""Offline quote source restricted to the isolated Playwright app."""
from time import time_ns

from research_backend.tests.evaluator_browser_app import app
from research_backend.app import recording_source, tick_history


def controlled_quotes(symbols):
    stamp = time_ns() // 1_000_000
    return "fixture-only", [
        dict(symbol=symbol, received_utc_ms=stamp, broker_ms=stamp, market_utc_ms=stamp,
             bid=1.0812, ask=1.0814, quality="CURRENT") for symbol in symbols
    ]


recording_source.read_quotes = controlled_quotes


def controlled_ticks(symbols, start, end, expected_feed):
    from research_backend.app.tick_history import Tick

    # Two equal events at every 250 ms boundary, including overlapping re-reads.
    received = time_ns() // 1_000_000
    ticks = [Tick(symbol, stamp, stamp, received, ordinal, 1.0812, 1.0814, 0., 0, 0., 6)
             for stamp in range((start+249)//250*250, end, 250)
             for symbol in symbols for ordinal in range(2)]
    return "fixture-only", ticks


tick_history.read_ticks = controlled_ticks


@app.post("/api/fixtures/recording-watch")
def recording_watch_fixture():
    """Four finished UTC minutes in disposable Playwright storage, including a later reversal."""
    from research_backend.app import db, quote_recording as rec, tick_capture

    now = rec.now_ms()
    base = (now // 60000 - 5) * 60000
    config = rec.RecordingConfig(mode="TICKS", symbols=["EURUSD"], minutes=4)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        key = rec.claim_locked(conn, config, None, base)
        conn.execute("UPDATE quote_recordings SET heartbeat_ms=? WHERE id=?", (now, key))
    for i, bid in enumerate([1.01, 1.07, 1.03, 1.09]):
        stamp = base + 60000 * i
        tick = tick_history.Tick("EURUSD", stamp, stamp, stamp + 1, 0, bid, bid + .001, 0., 0, 0., 6)
        for rows in ([tick], []):
            tick_capture.commit(tick_capture.next_window(key, now), "fixture-only", rows)
    return {"id": key}


@app.post("/api/fixtures/automation")
def automation_fixture():
    from research_backend.tests.automation_fixture import seed
    return seed()


@app.post("/api/fixtures/paper-portfolio")
def paper_fixture():
    from research_backend.tests.portfolio_fixture import seed
    return seed()


@app.post("/api/fixtures/forex-lab")
def forex_lab_fixture():
    from research_backend.tests.lab_fixture import window
    return [window(i) for i in range(8,12)]


@app.post("/api/fixtures/chart-practice")
def chart_practice_fixture():
    """Eight controlled minutes. The seventh minute is withheld until submission."""
    from research_backend.app import db, quote_recording as rec, tick_capture

    now = rec.now_ms()
    start = (now // 60_000 - 10) * 60_000
    config = rec.RecordingConfig(mode="TICKS", symbols=["EURUSD"], minutes=8)
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        key = rec.claim_locked(conn, config, None, start)
        conn.execute("UPDATE quote_recordings SET heartbeat_ms=? WHERE id=?", (now, key))
    for i,bid in enumerate([1.01,1.02,1.03,1.02,1.01,1.04,1.09,1.08]):
        stamp = start+i*60_000
        tick=tick_history.Tick("EURUSD",stamp,stamp,stamp+1,0,bid,bid+.001,0.,0,0.,6)
        for batch in ([tick], []):
            tick_capture.commit(tick_capture.next_window(key,now),"fixture-only",batch)
    return {"id":key}
