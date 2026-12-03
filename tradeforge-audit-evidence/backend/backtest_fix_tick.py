import json
import lzma
import os
import struct
from bisect import bisect_left
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


def run(storage):
    os.environ["TRADEFORGE_STORAGE"] = storage
    os.environ["TRADEFORGE_DATA_DIR"] = str(Path(storage, "research"))
    from tradeforge.api import app

    base = "/research/api"
    start = int(datetime(2025, 11, 13, 13, tzinfo=timezone.utc).timestamp())
    params = dict(symbol="EURUSD", timeframe="M1", source="DUKASCOPY_SAVED",
                  start=start, end=start+7200, tick_archive_range=True,
                  slippage_bps="1", commission_bps="1.5", target_r=2)
    quotes = []
    inputs = []

    def response_json(response, expected=200):
        assert response.status_code == expected, response.text
        return response.json()

    with TestClient(app, base_url="http://127.0.0.1") as http:
        for hour in (13, 14):
            path = Path(f"storage/t06-input/{hour}h_ticks.bi5")
            raw = path.read_bytes()
            import_result = response_json(http.post(base+"/market/import/bi5",
                params=dict(symbol="EURUSD", day="2025-11-13", hour=hour),
                files={"file":(path.name, raw, "application/octet-stream")}))
            t0 = start*1000+(hour-13)*3600000
            rows = [(t0+ms, ordinal, bid, ask) for ordinal, (ms, ask, bid, _, _) in
                    enumerate(struct.iter_unpack(">IIIff", lzma.decompress(raw)))]
            inputs.append(dict(path=path.as_posix(),sha256=sha256(raw).hexdigest(),rows=len(rows),
                               first_quote=rows[0],last_quote=rows[-1],tick_dataset=import_result["tick_dataset"]))
            quotes.extend(rows)
        complete = response_json(http.get(base+"/backtest",params=params))
        shifted_params = params | {"start":start+60}
        response = response_json(http.post(base+"/backtest/runs",json=shifted_params),201)
        save_id = response["id"]
        shifted = response_json(http.get(base+"/backtest", params=shifted_params))

    quotes.sort()
    times = [q[0] for q in quotes]
    bars = {}
    for ts, _, bid, _ in quotes:
        minute = ts//60000*60
        bar = bars.setdefault(minute, [bid,bid,bid,bid])
        bar[1], bar[2], bar[3] = max(bar[1],bid), min(bar[2],bid), bid
    assert len(bars) == 120
    paths = sorted(bars)
    expected = None
    slip, fee_rate, scale = Decimal("0.0001"), Decimal("0.00015"), Decimal("100000")
    # The chosen range opens one minute into the archived data, so its first signal is at index two of the original archive.
    for signal in paths[2:-1]:
        previous, current = bars[signal-60], bars[signal]
        if current[3] > previous[1]:
            direction, stop = 1, min(previous[2],current[2])/scale
        elif current[3] < previous[2]:
            direction, stop = -1, max(previous[1],current[1])/scale
        else:
            continue
        begin = (signal+60)*1000
        begin_idx = bisect_left(times, begin)
        entry_q = quotes[begin_idx]
        entry = Decimal(entry_q[3 if direction == 1 else 2])/scale*(1+slip*direction)
        risk = direction*(entry-stop)
        if risk <= 0:
            continue
        target = entry+direction*2*risk
        for index in range(begin_idx,len(quotes)):
            q = quotes[index]
            if index > begin_idx:
                assert q[0]-quotes[index-1][0] <= 60000
            executable = Decimal(q[2 if direction == 1 else 3])/scale
            stop_hit = direction*(executable-stop) <= 0
            target_hit = direction*(executable-target) >= 0
            expiry = q[0] >= begin+720000
            if not (stop_hit or target_hit or expiry):
                continue
            exit_price = executable*(1-slip*direction)
            commission = (entry+exit_price)*fee_rate
            result_r = (direction*(exit_price-entry)-commission)/risk
            expected = dict(signal=signal, previous_bid_units=previous, signal_bid_units=current,
                            direction=direction, entry=str(entry), stop=str(stop), target=str(target),
                            exit=str(exit_price), result_r=str(result_r), entry_quote=entry_q,
                            exit_quote=q, reason="TIME_LIMIT" if expiry else "STOP" if stop_hit else "TARGET",
                            path_length=index-begin_idx+1)
            break
        if expected:
            break

    assert expected
    first_trade = response["result"]["trades"][0]
    assert expected["signal"] == start+120
    assert shifted["trades"][0] == first_trade
    assert response["engine_version"] == 2
    for key in ("entry","stop","target","exit"):
        assert first_trade[key] == float(expected[key]), (key,first_trade,expected)
    assert first_trade["result_r"] == round(float(expected["result_r"]),4)
    assert first_trade["exit_reason"] == expected["reason"]
    assert (first_trade["entry_time_ms"],first_trade["entry_source_order"]) == expected["entry_quote"][:2]
    assert (first_trade["exit_time_ms"],first_trade["exit_source_order"]) == expected["exit_quote"][:2]
    checked_pages = []
    with TestClient(app,base_url="http://127.0.0.1") as http:
        after_restart = response_json(http.get(base+f"/backtest/runs/{save_id}"))
        assert after_restart == response
        for offset in sorted({0,min(16,expected["path_length"]-1),expected["path_length"]}):
            route = base+f"/backtest/runs/{save_id}/trades/0/quotes"
            page = response_json(http.get(route,params={"offset":offset,"limit":16}))
            actual = [(r["time_ms"],r["source_order"],r["bid_units"],r["ask_units"]) for r in page["items"]]
            expected_slice = quotes[begin_idx+offset:begin_idx+min(offset+16,expected["path_length"])]
            assert actual == expected_slice and page["total"] == expected["path_length"]
            checked_pages.append(dict(offset=offset, limit=16, returned=len(actual), total=page["total"],
                                      first=actual[0] if actual else None,last=actual[-1] if actual else None))
    return dict(inputs=inputs, params=shifted_params, unshifted_first_trade=complete["trades"][0], id=save_id, expected_first_trade=expected,
                observed_first_trade=first_trade, observed_quote_pages=checked_pages,
                restart_snapshot_matches=True, trade_count=response["result"]["count"],
                observed_gaps=response["result"]["replay_coverage"]["gaps"], shifted_window_start=start+60, shifted_first_trade=shifted["trades"][0])


with TemporaryDirectory(prefix="tradeforge-recorded-backtest-audit-") as storage:
    print(json.dumps(run(storage),indent=2))




