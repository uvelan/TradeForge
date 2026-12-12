"""Disposable recorded-evidence fixture. No active watch or native MT5 connection."""
from .evaluator_browser_app import app
from research_backend.app import main
from .recorded_clock_fixture import SEED
from .test_mt5_time_domains import clock, stamp
import json

# Ordinary terminal replays use the captured OHLC and the documented seasonal clock.
# The server clock is fixed so CI wall time cannot change which bars are completed.
main.datetime = clock(stamp("2026-12-10T12:00"))
main.mt5_symbols = lambda: [dict(name=s, description=s) for s in ("EURUSD","GBPUSD","USDJPY")]


def rates(symbol, timeframe, limit, *, include_latest, provenance):
    day, hour, feed = {"EURUSD": ("2026-12-09",12,"mt5:MetaQuotes-Demo"),
                       "GBPUSD": ("2026-06-11",13,"mt5:MetaQuotes-Demo"),
                       "USDJPY": ("2026-09-02",15,"mt5:undocumented")}[symbol]
    event = json.loads(SEED.read_bytes())
    shift = stamp(f"{day}T{hour:02d}:30") - event["confirmed_at"]
    provenance.update(feed_id=feed, price_basis="BID", timestamp_policy="UNVERIFIED_TIMESTAMP_DOMAIN")
    return [bar | dict(time=bar["time"]+shift) for bar in event["capture"]["primary"]["bars"]]


main.mt5_rates = rates

@main.app.post("/api/test/recorded-clock-fixtures")
def recorded_clock_fixtures():
    from .recorded_clock_fixture import seed
    return seed()


@main.app.post("/api/test/utc-chart-fixture")
def seed_archive():
    from research_backend.app.storage import write_partition
    bars = json.loads(SEED.read_bytes())["capture"]["primary"]["bars"]
    return write_partition("DUKASCOPY","utc-control","EURUSD","candles","M1","BID",
                           [bar | dict(time=bar["time"]-7200) for bar in bars])

@main.app.post("/api/test/saved-mt5-fixture")
def saved_mt5_fixture(kind: str = "winter", companion: bool = False, delayed: bool = False, late_ninth: bool = False, equal_receipts: bool = False, malformed: bool = False, same_day: bool = False, decoy: bool = False, before_receipt: bool = False, utc_native: bool = False):
    from research_backend.app.storage import write_partition
    event=json.loads(SEED.read_bytes())
    day,hour,feed = {"winter":("2026-12-09",12,"mt5-34f7bdfcb4b6"),
                     "summer":("2026-06-11",13,"mt5-34f7bdfcb4b6"),
                     "unknown":("2026-12-09",12,"mt5-undocumented"),
                     "ambiguous":("2026-10-25",3,"mt5-34f7bdfcb4b6")}[kind]
    shift=stamp(f"{day}T{hour:02d}:30")-event["confirmed_at"]
    symbol={"winter":"EURUSD","summer":"GBPUSD","unknown":"USDJPY","ambiguous":"XAUUSD"}[kind]
    if late_ninth and equal_receipts:
        symbol="XAUUSD"
    if companion:
        peers=[dict(time=stamp("2026-12-09T12:30"),open=1.2,high=1.21,low=1.19,close=1.2)]
        if late_ninth:peers.insert(0,dict(time=stamp("2026-12-09T12:29"),open=1.19,high=1.2,low=1.18,close=1.19))
        write_partition("MT5",feed,"GBPUSD","candles","M1","BID",peers)
    bars=[bar | dict(time=bar["time"]+shift) for bar in event["capture"]["primary"]["bars"]]
    if late_ninth:
        bars=[dict(bar,available_at=bar["time"]+60) for bar in bars]
        bars[-2]["available_at"]=bars[-1]["time"]+120
        if equal_receipts:bars[-1]["available_at"]=bars[-2]["available_at"]
    if same_day:
        from research_backend.app import saved_history
        main.datetime = saved_history.datetime = clock(stamp(f"{day}T10:31")-int(before_receipt))
    if malformed:
        bars = [dict(b, available_at=b["time"]+60) for b in bars]
        bars[-1]["available_at"] = bars[-1]["time"]+15
    if delayed:
        bars=[dict(bar,available_at=bar["time"]+60) for bar in bars]
        bars[-1]["available_at"]+=60
    offset = (hour-10)*3600
    if decoy:
        earlier = [dict(b, time=b["time"]-offset, available_at=b["available_at"]-offset,
                        **{key:b[key]+50 for key in ("open","high","low","close")}) for b in bars]
        write_partition("MT5",feed,symbol,"candles","M1","BID",earlier)
    if utc_native:
        bars = [dict(b,time=b["time"]-offset,available_at=b["available_at"]-offset) for b in bars]
        feed = "dukascopy-bi5-v2"
    return write_partition("DUKASCOPY" if utc_native else "MT5",feed,symbol,"candles","M1",event["provenance"]["primary"]["price_basis"],
                           bars) | {"feed_id":feed,"bars":bars}


@main.app.post("/api/test/long-selected-fixture")
def long_selected_fixture(count: int = 2010):
    from research_backend.app.storage import write_partition
    if count not in (10,2010):
        raise ValueError("Unsupported controlled row count")
    original=json.loads(SEED.read_bytes())["capture"]["primary"]["bars"]
    first=original[0]["time"]
    bars=[dict(original[i%10],time=first+i*60) for i in range(count)]
    part=write_partition("MT5","mt5-34f7bdfcb4b6","EURUSD","candles","M1","BID",bars)
    return dict(partition=part,bars=bars[:15])


@main.app.get("/api/test/review-step-count/{trade}")
def review_step_count(trade: str):
    from research_backend.app import db
    return db.one("SELECT count(*) AS count FROM decision_review_steps WHERE trade_id=?",(trade,))


@main.app.post("/api/test/overlap-fixture")
def overlap_fixture(broker: bool):
    from research_backend.app import saved_history, storage

    # Separate day from the existing December 9 fixtures in this shared browser catalog.
    close = stamp("2026-12-08T10:30")
    main.datetime = saved_history.datetime = clock(close+60)
    native = close + (7200 if broker else 0)
    provider, feed = ("MT5", "mt5-34f7bdfcb4b6") if broker else ("DUKASCOPY", "dukascopy-bi5-v2")
    bars = [dict(time=native-600+60*i, open=16.+i, high=17.+i, low=15.+i, close=16.+i) for i in range(10)]
    bars[-1]["available_at"] = native+60
    pins = [storage.write_partition(provider, feed, "EURUSD", "candles", "M1", "BID", batch)
            for batch in (bars, bars[:1])]
    return [{k:p[k] for k in ("id","sha256")} for p in pins]
