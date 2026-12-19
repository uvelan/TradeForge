"""Illustrative M1 inputs with no connection to storage, accounts or execution."""
from datetime import datetime

from . import candidate_trials
from .markets.contracts import digest
from .markets.feature_readiness import _features

CLOSE = int(datetime.fromisoformat("2026-02-04T05:07:00Z").timestamp()*1000)


def sample(market,other=False):
    fx = market=="FX"
    venue = "FX" if fx else "NSE"
    symbol = (("EURUSD","GBPUSD") if fx else ("ALPHA","BRAVO"))[int(other)]
    identity = digest(["SYNTHETIC",symbol])
    item = dict(identity=identity,symbol=symbol,venue=venue,tick_size=1 if fx else 5)
    prices = [110000,110020,110040] if fx else [10000,10100,10100,10100,10100,10100,10200]
    if other:
        prices = list(reversed(prices))
    bars = []
    for i,price in enumerate(prices):
        start = CLOSE-(len(prices)-i)*60000
        def book(p):
            return dict(open=p,high=p+5,low=p-5,close=p)
        bars.append(dict(start_ms=start,end_ms=start+60000,closed=True,count=2+i,gap=False,
                         bid=book(price),ask=book(price+5)))
    point = dict(identity=identity,symbol=symbol,venue=venue,ready=True,reasons=[],active=True,
                 source_ok=True,status="OPEN",available_bars=len(bars),last_close_ms=CLOSE,
                 expected_close_ms=CLOSE,age_ms=0,receipt_lag_ms=0)
    quote = dict(bid=prices[-1],ask=prices[-1]+5)
    assessment = dict(ready=True,reasons=[],order_authority=False,peers=[],frame="M1",lookback=len(bars),
                      bars=bars,primary=point,at_ms=CLOSE+3000,features=_features(bars,quote))
    cut = dict(item=item,pin=digest([item,assessment]),assessment=assessment)
    return dict(parent=digest(["SYNTHETIC",market,symbol,CLOSE]),cut=cut,market=market,symbol=symbol,
                min_rr_bps=20000,issuer=symbol,status="STUDY_ONLY",reason=None,**quote)


def make(market,peer):
    data = sample(market)
    other = sample(market,True) if peer else None
    row = candidate_trials.evaluate(data,other,digest(["SYNTHETIC",market,peer]),"demo",
                                    candidate_trials.implementation())
    return dict(row,mode="SYNTHETIC")
