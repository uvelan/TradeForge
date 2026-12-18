"""Lesson 11 acceptance tests, including the distinction from child-bar CRT."""
from datetime import date
from hashlib import sha256
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from research_backend.app import three_candle_backtest as replay
from research_backend.app.midnight_market import Bar
from research_backend.app.three_candle_crt import confirmation, execute, setup, simulate, summarize


def bar(t, o, h, l, c):
    return Bar(t, o, h, l, c, 1)


def reference():
    return [bar(0, 110, 120, 104, 106), bar(1, 106, 110, 100, 104),
            bar(2, 104, 111, 102, 108), bar(3, 108, 115, 99, 103),
            bar(4, 103, 110, 97, 101)]


def mirror(b):
    return bar(b.t, 220-b.o, 220-b.l, 220-b.h, 220-b.c)


def test_support_known_before_c1_and_mirrored_stop():
    bars = reference()
    long = setup(bars)
    short = setup(list(map(mirror, bars)))
    assert (long.key.t, long.side, long.stop, long.target) == (1, 1, 96, 115)
    assert (short.key.t, short.side, short.stop, short.target) == (1, -1, 124, 105)
    assert setup(bars[1:]) is None  # C1 cannot confirm its own key.
    bars[-2] = bar(3, 108, 115, 101, 103)
    assert setup(bars) is None


@pytest.mark.parametrize("raid", [
    (103, 110, 99, 101), (103, 116, 97, 101), (103, 110, 97, 99), (103, 110, 97, 98),
])
def test_no_touch_double_sweep_edge_or_outside_close(raid):
    assert setup(reference()[:-1] + [bar(4, *raid)]) is None


def test_full_parent_required_even_if_first_child_reclaims():
    q = np.array([[i*60000, 101, 102] for i in range(240)])
    q[2, 1] = 97
    _, children, gap = replay.build_bars(q[:15], 0, 14400, 900)
    assert gap is not None and len(children) == 1 and children[0].c == 101
    q[-1, 1] = 98
    _, children, gap = replay.build_bars(q, 0, 14400, 900)
    assert gap is None and len(children) == 16
    assert setup(reference()[:-1]+[bar(4, 101, 101, 97, children[-1].c)]) is None


def test_mss_requires_confirmed_lower_high_displacement_and_first_close():
    past = [bar(i, 98, h, 96, 99) for i, h in enumerate([101,102,110,103,101,105,103,102])]
    trigger = bar(8, 100, 108, 99, 107)
    assert confirmation(past, trigger, 1, "MSS") == (105, 5)
    assert confirmation(list(map(mirror, past)), mirror(trigger), -1, "MSS") == (115, 5)
    assert confirmation(past[:-1], trigger, 1, "MSS") is None
    assert confirmation(past, bar(8, 104, 112, 99, 106), 1, "MSS") is None
    assert confirmation(past+[trigger], trigger, 1, "MSS") is None


def test_cisd_uses_first_open_and_strict_close():
    prior = [bar(1,100,106,99,105), bar(2,105,106,100,101), bar(3,101,102,98,99)]
    assert confirmation(prior, bar(4,99,108,98,105), 1, "CISD") is None
    assert confirmation(prior, bar(4,99,108,98,106), 1, "CISD") == (105,2)
    assert confirmation(prior[1:], bar(4,99,108,98,106), 1, "CISD") is None


def attempt(quotes, *, short=False, gap=None):
    bars = reference()
    prior = [bar(1,100,106,99,105), bar(2,105,106,100,101)]
    triggers = [bar(100,101,109,100,107)]
    if short:
        bars, prior, triggers = [list(map(mirror, group)) for group in (bars, prior, triggers)]
    return simulate(setup(bars), prior, triggers, np.array(quotes), 100, 14400, 900, "CISD", gap)


def test_later_retest_uses_ask_then_bid_no_lookahead():
    quotes = [[1000000,104,105], [1000001,105,106], [1000002,104,105], [1000003,114,115]]
    result = attempt(quotes, gap=1300003)
    assert result["fill_ms"] == 1000002 and result["status"] == "unresolved_fill"
    result = attempt(quotes+[[1000004,115,116]])
    assert result["status"] == "target" and result["r"] == pytest.approx(10/9)
    assert result["exit_ms"] == 1000004
    assert attempt(quotes+[[1000004,115,116],[1000005,90,91]]) == result


def test_short_stop_slips_on_ask_and_pending_target_cancels():
    result = attempt([[1000001,115,116],[1000002,121,125]], short=True)
    assert result["status"] == "stop" and result["points"] == -10
    assert attempt([[1000001,115,116],[1000002,104,105]])["status"] == "cancelled"
    assert attempt([[14200000,104,105]])["status"] == "expired"
    assert attempt([[1000001,104,105],[14200000,107,108]])["status"] == "time"


def test_gap_cuts_off_later_quotes_and_unresolved_is_not_a_loss():
    q = np.array([[0,110,111],[301000,90,91]])
    prefix, bars, gap = replay.build_bars(q,0,14400,900)
    assert gap == 300000 and len(prefix) == 1 and not bars
    summary = summarize([attempt([[1000001,104,105]],gap=1300001)])
    assert summary["fills"] == 1 and summary["closed"] == 0 and summary["win_pct"] is None


def test_gap_after_confirmation_cutoff_does_not_change_a_missed_setup():
    def replay_gap(gap):
        return simulate(setup(reference()), [], [bar(0,103,106,100,102)], np.empty((0,3)),
                        0,14400,900,"MSS",gap)
    prior = replay_gap(None)
    assert prior["status"] == "no_confirmation"
    assert replay_gap(14100000) == replay_gap(14300000) == prior
    assert replay_gap(14099999)["status"] == "data_gap"


def test_daily_grace_only_covers_the_first_quote():
    q = np.array([[t*1000, 101, 102] for t in range(900, 86400, 60)])
    for step in (3600, 86400):
        stream, bars, gap = replay.build_bars(q, 0, 86400, step)
        assert gap is None and len(bars) == 86400//step
        assert len(stream) == len(q) and bars[0].v == (step-900)//60
    assert replay.build_bars(q, 0, 86400, 300)[2] == 300000
    assert replay.build_bars(q[:225], 0, 14400, 900)[2] == 300000
    late = q.copy()
    late[0, 0] += 1
    assert replay.build_bars(late, 0, 86400, 3600)[1:] == ([], 900000)
    assert replay.build_bars(q[:0], 0, 86400, 3600)[1:] == ([], 900000)
    interrupted = np.delete(q, slice(50, 55), axis=0)
    assert replay.build_bars(interrupted, 0, 86400, 3600)[2] == q[49, 0]+300000
    assert replay.build_bars(q[:-5], 0, 86400, 3600)[2] == q[-6, 0]+300000


@pytest.mark.parametrize("gap_minutes", [2, 5, 6])
def test_child_gap_keeps_existing_position_but_never_opens_a_new_one(monkeypatch, gap_minutes):
    day = date(2026, 1, 6)
    q = np.array([[i*60000, 104, 105] for i in range(1440) if not 3 <= i < 2+gap_minutes])
    q[3, 1:] = [110, 111]
    monkeypatch.setattr(replay, "source", lambda request: (None, replay.DEMO, {}, "test"))
    prior = np.array([[i*60000, 104, 105] for i in range(-1440, 0)])
    monkeypatch.setattr(replay, "sessions", lambda *args: [(day-replay.DAY, -86400, prior), (day, 0, q)])
    monkeypatch.setattr(replay, "setup", lambda high: setup(reference()) if high and high[-1].t == -14400 else None)
    monkeypatch.setattr(replay.crt_peers, "load", lambda *a, **kw: ({"available":False}, {}, {}))
    order = dict(start=0, direction="long", confirmed=60, entry=105, stop=95, target=110, status="expired")
    monkeypatch.setattr(replay, "simulate", lambda *a: order)
    monkeypatch.setattr(replay.crt_entries, "compare", lambda *a: dict.fromkeys(replay.crt_entries.KINDS, order))
    observed = []

    def inspect_child(*args):
        _, bars, quotes, step, cutoff = args[-2]
        assert len(bars) == 3 and step == 60
        case = execute(order, quotes, 14100000, cutoff)
        assert case["fill_ms"] == 120000
        observed.append(case["status"])
        late = execute(dict(order, armed=120), quotes, 14100000, cutoff)
        assert late["status"] == "data_gap" and "fill_ms" not in late
        return {name: dict.fromkeys(replay.phase3.KINDS, case) for name in ("MTF", "NESTED")}

    monkeypatch.setattr(replay.phase3, "compare", inspect_child)
    replay.backtest(replay.Study(symbol="EURUSD", frames="H4/M15", phase2=True, phase3=True,
                                 child_frame="M1", start=day, end=day))
    assert set(observed) == ({"target"} if gap_minutes <= 5 else {"unresolved_fill"})


def test_cost_only_charges_verified_closes_once_and_changes_summary():
    trade = dict(points=4, r=0.2, risk_points=20, status="time", fill_ms=1)
    unresolved = dict(status="unresolved_fill", fill_ms=2)
    replay.deduct_cost([trade, unresolved], 5)
    replay.deduct_cost([trade], 5)  # a second comparison can reference the very same fill
    assert trade["gross_points"] == 4 and trade["points"] == -1
    assert "r" not in unresolved
    stats = summarize([trade, unresolved])
    assert stats["net_r"] == -0.05 and stats["wins"] == 0 and stats["pips"] == -0.1
    for bad in (-1, True, 0.5):
        with pytest.raises(ValueError):
            replay.Study(symbol="NZDUSD", frames="D1/H1", start="2021-12-18",
                         end="2026-12-17", extra_cost_points=bad)


def test_extended_quotes_are_feed_checked_and_prioritize_new_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "ARCHIVE", tmp_path/"midnight-history")
    request = replay.Study(symbol="EURUSD", frames="D1/H1", start="2021-12-18", end="2026-12-17")
    with pytest.raises(ValueError):
        replay.Study(**{**request.model_dump(), "end":"2026-12-18"})

    def manifest(folder, days, feed=replay.DEMO):
        folder.mkdir(parents=True, exist_ok=True)
        parts = [dict(symbol="EURUSD", day=d, file=f"EURUSD-{d}.parquet") for d in days]
        (folder/"manifest.json").write_text(json.dumps(dict(feed=feed, broker_clock="Europe/Helsinki",
            basis="bid/ask integer 1e-5", partitions=parts)))

    extra = tmp_path/"crt-five-year"/"mt-extra"
    manifest(extra, ["2021-12-17", "2026-12-17"])
    with pytest.raises(replay.InsufficientCoverage, match="2021-12-19 UTC"):
        replay.source(request)
    manifest(tmp_path/"crt-extra-history", ["2026-12-16", "2026-12-17"])
    request = request.model_copy(update={"start": request.end})
    root, feed, days, digest = replay.source(request)
    assert feed == replay.DEMO and len(digest) == 64
    assert (root/days[request.end]["file"]).parent == extra
    assert (root/days[date(2026,12,16)]["file"]).parent == tmp_path/"crt-extra-history"
    manifest(extra, ["2021-12-17"], "wrong-feed")
    with pytest.raises(ValueError, match="Unsupported Midnight"):
        replay.source(request)


def test_combined_metrics_sort_by_exit_and_use_each_trades_stop_distance():
    from scripts.crt_pair_study import metrics
    fills = [dict(fill_ms=2, exit_ms=7, points=10, gross_points=15, risk_points=20, r=0.5, status="time"),
             dict(fill_ms=1, exit_ms=8, points=-20, gross_points=-15, risk_points=20, r=-1, status="time"),
             dict(fill_ms=8, exit_ms=9, points=-5, gross_points=0, risk_points=10, r=-0.5, status="time"),
             dict(fill_ms=10, status="unresolved_fill")]
    s = metrics(fills)
    assert (s["closed"], s["unresolved"], s["overlapping_entries"], s["peak_positions"]) == (3, 1, 1, 2)
    assert (s["net_r"], s["max_dd_r"], s["spread_only_r"], s["extra_one_pip_r"]) == (-1, 1.5, 0, -2)


def test_pair_report_validates_inputs_and_exports_spread_only_gross_points(tmp_path, monkeypatch):
    import csv
    import gzip
    from scripts import crt_pair_study as batch

    folder = tmp_path/"evidence"
    folder.mkdir()
    monkeypatch.setattr(batch, "PAIRS", ("EURUSD",))
    monkeypatch.setattr(batch, "FEEDS", {"mt5":"MetaQuotes"})
    path = folder/"MetaQuotes-EURUSD.json.gz"
    record = {}
    for model, options in batch.SPECS.items():
        req = replay.Study(symbol="EURUSD", start="2024-02-29", end="2028-02-29", phase2=True, **options)
        record[model] = dict(request=req.model_dump(mode="json"), feed=replay.DEMO,
                             manifest_sha256="same", cases=[])
    record["P2"]["cases"].append(dict(session="2028-02-29", fill_ms=1, exit_ms=2, status="time",
                                      points=15, risk_points=30, r=0.5))

    def generate():
        path.write_bytes(gzip.compress(json.dumps(record).encode()))
        batch.report(folder)

    generate()
    with (tmp_path/"fills.csv").open(encoding="utf-8-sig") as f:
        assert next(csv.DictReader(f))["gross_points"] == "15"
    with (tmp_path/"annual.csv").open(encoding="utf-8-sig") as f:
        assert [r["year_start"] for r in csv.DictReader(f) if r["closed"] == "1"] == ["2028-02-29"]*4
    record["P3"]["request"]["child_frame"] = "M3"
    with pytest.raises(ValueError, match="Inconsistent study"):
        generate()
    record["P3"]["manifest_sha256"] = "other"
    with pytest.raises(ValueError, match="Different quote archives"):
        generate()


def test_session_endpoint_distinguishes_missing_history_from_no_trades(client, monkeypatch):
    from scripts.crt_phase_report import report

    day = date(2026,1,6)
    monkeypatch.setattr(replay,"source",lambda request:(None,replay.DEMO,{},"test"))
    monkeypatch.setattr(replay,"sessions",lambda *args:[(day,0,np.empty((0,3),dtype=np.int64))])
    response = client.post("/api/three-candle-crt/sessions",
                           json=dict(start=str(day),end=str(day),symbol="GBPUSD"))
    assert response.status_code == 422 and "minute history" in response.text
    study = replay.SessionStudy(symbol="GBPUSD", start=day, end=day)
    assert list(report(study)) == [dict(feed="mt5",symbol="GBPUSD",start=str(day),
                                        end=str(day),model="insufficient coverage")]


def test_api_reads_verified_partitions_and_rejects_tampering(client, tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "ARCHIVE", tmp_path)
    parts = []
    for day in (date(2026,1,5), date(2026,1,6)):
        start = (day-date(1970,1,1)).days*86400000
        times = list(range(start,start+86400000,60000))
        path = tmp_path/f"GBPUSD-{day}.parquet"
        pq.write_table(pa.table(dict(ms=times,bid=[120000]*1440,ask=[120003]*1440)),path)
        parts.append(dict(symbol="GBPUSD",day=str(day),file=path.name,rows=len(times),
                          sha256=sha256(path.read_bytes()).hexdigest()))
    (tmp_path/"manifest.json").write_text(json.dumps(dict(partitions=parts,feed=replay.DEMO,
        broker_clock="Europe/Helsinki",basis="bid/ask integer 1e-5")))
    url = "/api/three-candle-crt/backtest"
    data = dict(start="2026-01-06",end="2026-01-06",symbol="GBPUSD",frames="H4/M15")
    response = client.post(url,json=data)
    assert response.status_code == 200, response.text
    assert response.json()["coverage"]["slots"] == 6
    assert response.json()["branches"]["MSS"]["summary"]["closed"] == 0
    assert "entries" not in response.json()
    comparison = client.post(url,json=dict(data,phase2=True)).json()
    assert comparison["branches"] == response.json()["branches"]
    for mode in ("MSS", "CISD"):
        zones = comparison["entries"][mode]
        assert set(zones) == {"FVG", "OB", "IFVG", "BREAKER"}
        assert all(z["summary"]["armed"] == 0 for z in zones.values())
    assert client.post(url,json=dict(data,phase2="true")).status_code == 422
    assert client.post(url,json=dict(data,phase3=True)).status_code == 422
    options = dict(data,phase2=True,phase3=True)
    for frame in ("M1","M3"):
        full = client.post(url,json=dict(options,child_frame=frame)).json()
        assert full["child_frame"] == frame
        assert full["branches"] == comparison["branches"] and full["entries"] == comparison["entries"]
        assert not full["peer"]["available"] and set(full["confluence"]) == {"MTF","NESTED"}
    assert client.post(url,json=dict(options,child_frame="M5")).status_code == 422
    expanded = client.post(url,json=dict(options,expanded=True)).json()
    assert expanded["branches"] == response.json()["branches"]
    assert expanded["comparisons"] == {"MSS":{}, "CISD":{}}
    assert client.post(url,json=dict(data,expanded=True)).status_code == 422
    sessions = client.post("/api/three-candle-crt/sessions",
                           json={k:v for k,v in data.items() if k!="frames"}).json()
    assert len(sessions["studies"]) == 19
    assert all(s["summary"]["closed"]==0 for s in sessions["studies"])
    assert client.post(url,json=dict(options,phase3="true")).status_code == 422
    assert client.post(url,json=dict(data,broker="../")).status_code == 422
    assert client.post(url,json=dict(data,frames="D1/H1")).status_code == 422
    path.write_bytes(b"changed")
    response = client.post(url,json=data)
    assert response.status_code == 422 and "checksum" in response.text
