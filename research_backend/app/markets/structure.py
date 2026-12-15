"""Cash-market conditions on completed minutes. No peeking at the entry candle."""
from typing import Literal
from pydantic import Field, model_validator
from .contracts import Input, valid_symbol


class Structure(Input):
    pattern: Literal["BREAK","SWEEP","FVG","BLOCK","CRT","SMT"]
    minutes: Literal[1,3,5,10,15,30,60]
    lookback: int = Field(default=3,ge=2,le=30)
    comparison: str = ""

    @model_validator(mode="after")
    def pair(self):
        if self.pattern=="SMT":
            if not valid_symbol("NSE",self.comparison):
                raise ValueError("Choose a comparison symbol")
        elif self.comparison:
            raise ValueError("Comparison requires SMT")
        return self


def aggregate(bars,n,minutes,length):
    # Only session-aligned, entirely closed groups. Reject gaps and partial edges.
    end=n-n%minutes
    first=end-length*minutes
    if first<0:
        return []
    rows=bars[first:end]
    if any(b[0]!=rows[0][0]+i*60000 for i,b in enumerate(rows)):
        return []
    groups=[]
    for i in range(0,len(rows),minutes):
        chunk=rows[i:i+minutes]
        groups.append((chunk[0][0],chunk[0][1],max(x[2] for x in chunk),
                       min(x[3] for x in chunk),chunk[-1][4],sum(x[5] for x in chunk)))
    return groups


def matches(rule,side,bars,n,peers=None,symbol=None):
    series=aggregate(bars,n,rule.minutes,rule.lookback+1)
    if not series:
        return False
    last=series[-1]
    previous=series[:-1]
    high=max(x[2] for x in previous)
    low=min(x[3] for x in previous)
    long=side==1
    breach=last[3]<low if long else last[2]>high
    inside=low<last[4]<high
    if rule.pattern=="BREAK":
        return last[4]>high if long else last[4]<low
    if rule.pattern=="SWEEP":
        return breach and inside and (last[2]<=high if long else last[3]>=low)
    if rule.pattern=="CRT":
        ref=previous[-1]
        return ref[3]<last[4]<ref[2] and (last[3]<ref[3] and last[2]<=ref[2] if long
                                          else last[2]>ref[2] and last[3]>=ref[3])
    if rule.pattern=="FVG":
        return last[3]>previous[-2][2] if long else last[2]<previous[-2][3]
    if rule.pattern=="BLOCK":
        # Last opposing body before a displacement close, first revisit and rejection.
        for i in range(len(previous)-2, -1,-1):
            base=previous[i]
            if side*(base[4]-base[1])>=0:
                continue
            edge=base[2] if long else base[3]
            touch=last[3]<=edge if long else last[2]>=edge
            return (side*(previous[i+1][4]-edge)>0 and touch and side*(last[4]-edge)>0
                    and all((b[3]>edge if long else b[2]<edge) for b in previous[i+2:]))
        return False
    if symbol==rule.comparison or not peers or rule.comparison not in peers:
        return False
    other=aggregate(peers[rule.comparison],n,rule.minutes,rule.lookback+1)
    if not other or [a[0] for a in other]!=[a[0] for a in series]:
        return False
    held=other[-1][3]>=min(t[3] for t in other[:-1]) if long else other[-1][2]<=max(t[2] for t in other[:-1])
    return breach and inside and held
