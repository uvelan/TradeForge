"""Controlled M5 partitions for the Windows-local journal round trip."""
from datetime import UTC, datetime
import json
import sys

from research_backend.app import db, storage


def prepare():
    fixtures = []
    for day, count, scenario in (("2020-01-06", 3, "delayed"), ("2020-02-03", 3, "source-error"),
                                 ("2020-03-02", 5000, "long")):
        start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())
        pins = {}
        for symbol, price in (("EURUSD", 110000), ("GBPUSD", 130000)):
            if scenario == "source-error" and symbol == "GBPUSD":
                continue
            rows = []
            for i in range(count):
                t = start + i * 300
                units = price + i
                row = dict(time=t, open=units / 100000, high=(units+2) / 100000,
                           low=(units-1) / 100000, close=(units+1) / 100000)
                if scenario == "delayed" and symbol == "GBPUSD" and i == 0:
                    row["available_at"] = t + 600
                rows.append(row)
            part = storage.write_partition("DUKASCOPY", "controlled-decision", symbol,
                                           "candles", "M5", "BID", rows)
            pins[symbol] = {key:part[key] for key in ("id","sha256")}
        fixtures.append(dict(scenario=scenario, start=start, count=count, pins=pins))
    return fixtures


def numbered_decision():
    start = int(datetime(2020, 3, 3, 12, tzinfo=UTC).timestamp())
    pins = {}
    for symbol, frame, step, feed, price in (
        ("EURUSD", "M5", 300, "controlled-primary-m5", 110000),
        ("GBPUSD", "H1", 3600, "controlled-peer-h1", 130000),
    ):
        rows = [dict(time=start+i*step, open=(price+i)/100000, high=(price+i+2)/100000,
                     low=(price+i-1)/100000, close=(price+i+1)/100000) for i in range(7200//step)]
        part = storage.write_partition("DUKASCOPY", feed, symbol, "candles", frame, "BID", rows)
        pins[symbol] = {key:part[key] for key in ("id","sha256")}
    return dict(start=start, pins=pins)


def london():
    from research_backend.tests.test_london_setup import fixture
    start,primary,peer=fixture()
    pins={}
    for symbol,lane in (("EURUSD",primary),("GBPUSD",peer)):
        from research_backend.app.historical_csv import import_csv, source_name, CSV_HEADER
        day=datetime.fromtimestamp(start,UTC).date()
        lines=[",".join(CSV_HEADER)]
        for row in lane["candles"]:
            lines.append(",".join([datetime.fromtimestamp(row["time"],UTC).isoformat(),*[str(row[k]) for k in ("open","high","low","close")],"1"]))
        receipt=import_csv(("\n".join(lines)+"\n").encode(),symbol,day,source_name(symbol,day))
        partition=next(p for p in receipt["candle_datasets"] if p["timeframe"]=="M1")
        pins[symbol]={key:partition[key] for key in ("id","sha256")}
    from research_backend.app.london_setup import closed_quarters
    from research_backend.app.smt import detect_smt
    from research_backend.app.smt_history import scope_key, record_smt
    provenance={"timeframe":"M15","authority":"CONTROLLED_ARCHIVE"}
    quarters=[]
    for side,symbol,lane in (("primary","EURUSD",primary),("comparison","GBPUSD",peer)):
        bars=[value[0] for value in closed_quarters({r["time"]:r for r in lane["candles"]}).values()]
        quarters.append(bars)
        part=storage.write_partition("DUKASCOPY","dukascopy-web-m1-v1",symbol,"candles","M15","BID",[b.model_dump() for b in bars])
        provenance[side]=dict(dataset_id=part["id"],sha256=part["sha256"],source="DUKASCOPY_SAVED",symbol=symbol,feed_id="dukascopy-web-m1-v1",price_basis="BID")
    rules=dict(period=2,alignment_bars=0,tolerance_bps=0.5,confirmation_bars=1)
    events=detect_smt(*quarters,2,900,alignment_bars=0,tolerance_bps=0.5,confirmation_bars=1)
    for event in events:
        event["chart_cutoff"]=event["transitions"][-1]["time"]
    record_smt(events,scope_key(provenance,rules),provenance,rules)
    return dict(start=start,pins=pins)


def london_quote_control():
    import lzma
    import struct
    from research_backend.app.historical_import import import_bi5
    quotes=[(179990,110124,110122),(180001,110125,110123),(180500,110180,110178),(180999,110190,110188)]
    payload=lzma.compress(b"".join(struct.pack(">IIIff",ms,ask,bid,1,1) for ms,ask,bid in quotes))
    return import_bi5(payload,"EURUSD",datetime(2026,1,15,tzinfo=UTC),10)["source"]


if __name__ == "__main__":
    if sys.argv[1:] == ["counts"]:
        print(json.dumps({table:db.one(f"SELECT count(*) AS n FROM {table}")["n"]
                          for table in ("journal_entries", "chart_snapshots", "trades", "plan_paper_events")}))
    elif sys.argv[1:] == ["london-quote-control"]:
        print(json.dumps(london_quote_control()))
    elif sys.argv[1:] == ["london"]:
        print(json.dumps(london()))
    elif sys.argv[1:] == ["numbered"]:
        print(json.dumps(numbered_decision()))
    elif not sys.argv[1:]:
        print(json.dumps(prepare()))
    else:
        raise SystemExit("Expected no argument or counts")
