"""Offline audit oracle. Reads immutable catalog and Parquet, no product imports."""
from datetime import UTC, datetime
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from pyarrow.parquet import ParquetFile

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "storage/research"
OUT = Path(__file__).resolve().parent
FEED = "dukascopy-web-m1-v1"
PRICE_FIELDS = ("open", "high", "low", "close")


def stamp(clock):
    return int(datetime.fromisoformat(clock.replace("Z", "+00:00")).timestamp())


def utc(value):
    return datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def dump(file, data):
    (OUT / file).write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")


def read_market():
    with sqlite3.connect(f"{(STORE / 'tradeforge.sqlite3').as_uri()}?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        catalog = db.execute(
            "SELECT * FROM datasets WHERE provider='DUKASCOPY' AND feed_id=? AND "
            "price_basis='BID' AND kind='candles' AND timeframe='M5' ORDER BY symbol, first_time",
            (FEED,),
        ).fetchall()
    market, provenance = {}, []
    for entry in catalog:
        path = STORE / "market" / entry["relative_path"]
        assert sha256(path.read_bytes()).hexdigest() == entry["sha256"], path
        rows = ParquetFile(path).read(columns=["time", *PRICE_FIELDS]).to_pylist()
        assert len(rows) == entry["rows_count"]
        grid = list(range(rows[0]["time"], rows[-1]["time"] + 300, 300))
        times = [r["time"] for r in rows]
        assert sorted(set(times)) == times
        assert utc(times[0]) == entry["first_time"].replace("+00:00", "Z")
        assert utc(times[-1]) == entry["last_time"].replace("+00:00", "Z")
        provenance.append(dict(entry) | {"internal_missing_m5_opens_utc": [utc(s) for s in sorted(set(grid)-set(times))]})
        market.setdefault(entry["symbol"], []).extend(
            [{"time": r["time"], **{k: D(str(r[k])) for k in PRICE_FIELDS}} for r in rows]
        )
    return market, provenance


def average(values, period, alpha=None):
    if alpha is None:
        return [sum(values[i-period+1:i+1]) / period for i in range(period-1, len(values))]
    seed = sum(values[:period], D(0)) / period
    values = values[period:]
    result = [seed]
    for value in values:
        result.append(alpha * value + (1-alpha) * result[-1])
    return result


def numeric(rows, name, p):
    close = [r["close"] for r in rows]
    high = [r["high"] for r in rows]
    low = [r["low"] for r in rows]
    n = len(rows)
    averages = {"sma": "SMA", "ema": "EMA", "wma": "WMA"}
    ema_alpha, wilder_alpha = D(2)/(p+1), D(1)/p
    tr = [high[0] - low[0]] + [max(h-l, abs(h-c), abs(l-c)) for h, l, c in zip(high[1:], low[1:], close)]
    result = {}

    def put(label, values, offset=None):
        values = list(values)
        pad = n - len(values) if offset is None else offset
        result[label] = [None] * pad + values
        assert len(result[label]) == n

    def windows(values, size=p):
        return [values[i-size+1:i+1] for i in range(size-1,len(values))]

    def percent(v, lo, hi):
        return 100 * (v-lo)/(hi-lo) if hi != lo else D(50)

    if name in averages:
        if name == "wma":
            put("WMA", (2 * sum((i+1)*x for i,x in enumerate(w))/(p*(p+1)) for w in windows(close)))
        else:
            put(averages[name], average(close,p,ema_alpha if name=="ema" else None))
    if name in ("bollinger","keltner"):
        if name == "bollinger":
            center = average(close,p)
            widths = [2 * (sum((x-m)**2 for x in w)/p).sqrt() for w,m in zip(windows(close),center)]
        else:
            center = average(close,p,ema_alpha)
            widths = [2*x for x in average(tr,p,wilder_alpha)]
        put("Upper", (m+w for m,w in zip(center,widths)))
        put("Basis", center)
        put("Lower", (m-w for m,w in zip(center,widths)))
    if name == "donchian":
        put("Upper", map(max,windows(high)))
        put("Lower", map(min,windows(low)))
    if name in ("rsi","stochrsi"):
        deltas = [b-a for a,b in zip(close,close[1:])]
        plus = average([max(d,0) for d in deltas],p,wilder_alpha)
        minus = average([max(-d,0) for d in deltas],p,wilder_alpha)
        rsi = [100*u/(u+d) if u+d else D(50) for u,d in zip(plus,minus)]
        if name == "rsi":
            put("RSI",rsi)
        else:
            k = [percent(w[-1], min(w),max(w)) for w in windows(rsi)]
            put("%K",k)
            put("%D",average(k,3))
    if name in ("atr","natr","supertrend"):
        atr = average(tr,p,wilder_alpha)
        if name == "atr":
            put("ATR",atr)
        if name == "natr":
            put("NATR",(100*a/c for a,c in zip(atr,close[p-1:])))
        if name == "supertrend":
            mid = [(h+l)/2 for h,l in zip(high[p-1:], low[p-1:])]
            top = [m+3*a for m,a in zip(mid,atr)]
            bottom = [m-3*a for m,a in zip(mid,atr)]
            upper, lower, bull = top[0], bottom[0], False
            line = [upper]
            for i in range(1,len(atr)):
                previous, current = close[p-2+i:p+i]
                if previous > upper or top[i] < upper:
                    upper = top[i]
                if previous < lower or bottom[i] > lower:
                    lower = bottom[i]
                if current > upper and not bull:
                    bull = True
                elif current < lower and bull:
                    bull = False
                line.append(lower if bull else upper)
            put("SuperTrend", line)
    if name == "macd":
        fast = max(1,round(D(p)*12/26))
        a = average(close,fast,D(2)/(fast+1))[p-fast:]
        b = average(close,p,ema_alpha)
        macd = [x-y for x,y in zip(a,b)]
        sig = average(macd,9,D(1)/5)
        put("MACD",macd)
        put("Signal",sig)
        put("Histogram",(m-s for m,s in zip(macd[8:],sig)))
    if name == "swings":
        for label, series, cmp in (("Swing high", high, max),("Swing low",low,min)):
            points = [None] * (2*p)
            for w in windows(series, 2*p+1):
                value = cmp(w)
                points.append(value if value == w[p] and w.count(value)==1 else None)
            put(label,points)
    if name == "roc":
        put("ROC",(100*(b/a-1) for a,b in zip(close,close[p:])))
    if name == "adx":
        up = [max(0,b-a) for a,b in zip(high,high[1:])]
        down = [max(0,a-b) for a,b in zip(low,low[1:])]
        plus = average([a if a>b else 0 for a,b in zip(up,down)],p,wilder_alpha)
        minus = average([b if b>a else 0 for a,b in zip(up,down)],p,wilder_alpha)
        t = average(tr[1:],p,wilder_alpha)
        a = [100*u/z if z else 0 for u,z in zip(plus,t)]
        b = [100*d/z if z else 0 for d,z in zip(minus,t)]
        dx = [100*abs(u-d)/(u+d) if u+d else D(0) for u,d in zip(a,b)]
        put("+DI",a)
        put("-DI",b)
        put("ADX",average(dx,p,wilder_alpha))
    if name == "stochastic":
        k = [percent(c,min(l),max(h)) for c,l,h in zip(close[p-1:],windows(low),windows(high))]
        put("%K",k)
        put("%D",average(k,3))
    if name == "cci":
        typical = [h+l+c for h,l,c in zip(high,low,close)]
        output = []
        for w,m in zip(windows(typical),average(typical,p)):
            mad = sum(abs(x-m) for x in w)/p
            output.append((w[-1]-m)/(D("0.015")*mad) if mad else D(0))
        put("CCI",output)
    assert result
    return result


NUMERIC = {
    "sma":20,"ema":20,"wma":20,"bollinger":20,"donchian":20,"rsi":14,"atr":14,"macd":26,
    "swings":3,"roc":12,"natr":14,"adx":14,"stochastic":14,"stochrsi":14,"cci":20,
    "keltner":20,"supertrend":10,
}


def numeric_cases(rows):
    output = {}
    for name, default in NUMERIC.items():
        for period in {default, 5}:
            lines = numeric(rows,name,period)
            evidence = {}
            for label, values in lines.items():
                activated = [i for i,x in enumerate(values) if x is not None]
                marks = {0,95,96,97,143,144,145,179,180,181}
                for i in activated[:2]:
                    marks.update([max(0,i-1), i, i+1])
                evidence[label] = [
                    {"index":i,"open_utc":utc(rows[i]["time"]),"closed_by_utc":utc(rows[i]["time"]+300),
                     "anchor_utc":utc(rows[i-period]["time"]) if name=="swings" and values[i] is not None else utc(rows[i]["time"]),
                     "value":values[i]}
                    for i in sorted(marks)
                ]
            output[f"IND-{name.upper()}-P{period}"] = evidence
    return output


if __name__ == "__main__":
    market, provenance = read_market()
    primary = [r for r in market["EURUSD"] if utc(r["time"]).startswith("2026-11-13")]
    assert len(primary)==264
    dump("provenance.json",provenance)
    dump("nov13-eurusd-m5-source.json",[{**r,"time":utc(r["time"])} for r in primary])
    dump("numerical-expectations.json",numeric_cases(primary))

