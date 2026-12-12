import pytest

from research_backend.app import db, main, saved_history, storage
from test_same_day_replay import CLOSE, FEED, URL, clock

DUKA = "dukascopy-bi5-v2"


def candles(offset=0):
    return [dict(time=CLOSE+offset-600+i*60, open=16.+i, high=17.+i, low=15.+i, close=16.+i,
                 available_at=CLOSE+offset-540+i*60) for i in range(10)]


def freeze(monkeypatch, now):
    for mod in (main, saved_history):
        monkeypatch.setattr(mod, "datetime", clock(now))


@pytest.mark.parametrize("provider,offset", [("DUKASCOPY",0),("MT5",7200)])
@pytest.mark.parametrize("case", ["future","conflict","duplicate","late"])
@pytest.mark.parametrize("reverse",[False,True])
def test_slot_selection(client, monkeypatch, provider, offset, case, reverse):
    freeze(monkeypatch, CLOSE if case=="future" else CLOSE+60)
    bars = candles(offset)
    second = bars[-1].copy()
    if case=="future":
        second.update(time=CLOSE+offset,available_at=CLOSE+offset+60)
    if case=="conflict":
        second.update(open=25.5,available_at=CLOSE+offset+120)
    if case=="late":
        bars[-2]["available_at"] = CLOSE+offset+60
    def write(values):
        return storage.write_partition(provider, FEED if offset else DUKA,"EURUSD","candles","M1","BID",values)
    if reverse:
        b,a = write([second]),write(bars)
    else:
        a,b = write(bars),write([second])
    args = dict(source=provider+"_SAVED",symbol="EURUSD",timeframe="M1",
                start=CLOSE-600,end=CLOSE+60,range_domain="UTC")
    def results():
        responses = [client.get("/api/market/candles",params=args),client.post(URL,json=args),
                     client.post(URL,json=args|dict(window_bars=5000))]
        print(provider,case,a["id"],b["id"],[r.status_code for r in responses])
        return responses
    replies = results()
    if case=="conflict":
        assert [r.status_code for r in replies]==[409]*3
        assert not db.rows("SELECT id FROM replay_sessions")
        return
    if case=="late":
        assert replies[1].status_code==409
        assert replies[1].headers.get("X-Replay-Error")=="NON_PREFIX_RECEIPTS"
        replies.pop(1)
    def check(responses):
        for response in responses:
            assert response.is_success,response.text
            pane=response.json().get("market",response.json())
            assert [bar["open"] for bar in pane["candles"]]==list(range(16,26))
            assert {p["id"] for p in pane["partitions"]}==({a["id"]} if case=="future" else {a["id"],b["id"]})
    check(replies)
    if case=="future":
        (storage.MARKET_DIR/b["relative_path"]).write_bytes(b"damaged fixture")
        check(results())
        freeze(monkeypatch,CLOSE+60)
        assert [r.status_code for r in results()]==[409]*3
        freeze(monkeypatch,CLOSE)
        # An unrelated future feed must not consume identity or file budgets.
        storage.write_partition(provider,"another-feed","EURUSD","candles","M1","BID",[second])
        check(results())
        freeze(monkeypatch,CLOSE+60)
        assert [r.status_code for r in results()]==[409]*3
