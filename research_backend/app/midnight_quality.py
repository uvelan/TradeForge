"""Execution forecasts. The only permitted policy change is to abstain."""
from collections import Counter
from dataclasses import dataclass, field
from math import sqrt

import numpy as np

from .midnight_market import stamp


def snapshot(q, when, cfg):
    """Features use only ticks in the trailing minute, up to the decision."""
    end = when*1000
    left,right = q[:,0].searchsorted([end-60000,end+1])
    ticks = q[left:right]
    if not len(ticks):
        return None
    ms,bid,ask = map(int,ticks[-1])
    age, spread = end-ms, ask-bid
    if age>cfg["quote_max_age_ms"] or not 0<=spread<=cfg["spread_max_points"]:
        return None
    count = len(ticks)
    bucket = (int(count>=30)+int(count>=90))*4 + 2*int(age>=1000)+int(spread>=10)
    return dict(bucket=bucket,age_ms=age,spread=spread,ticks=count,bid=bid,ask=ask)


def label(q, when, cfg):
    """Whether the next 30 s stayed fresh and within the absolute spread limit."""
    start = when*1000
    end = start+30000
    i,j = q[:,0].searchsorted([start+1,end+1])
    # Require observed quotes bracketing the horizon. Never label a truncated tail.
    if i==0 or not len(q) or q[-1,0]<end:
        return None
    ticks = q[i:j]
    if np.any(np.diff(q[i-1:j,0])>cfg["quote_max_age_ms"]) or end-q[j-1,0]>cfg["quote_max_age_ms"]:
        return "stale"
    widths = ticks[:,2]-ticks[:,1]
    if np.any((widths<0)|(widths>cfg["spread_max_points"])):
        return "wide"
    return "clean"


def windows(q, day, cfg):
    for t in range(stamp(day,2),stamp(day,5),180):
        features = snapshot(q,t,cfg)
        if features is not None:
            result = label(q,t,cfg)
            if result:
                yield (t,features["bucket"],features["ticks"],features["age_ms"],features["spread"],result)


def upper_bound(wins, n):
    """Wilson upper endpoint for a 95% binomial interval, used as a heuristic."""
    z = 1.96
    return (wins+z*z/2+z*sqrt(wins*(1-wins/n)+z*z/4))/(n+z*z)


@dataclass
class Quality:
    buckets: dict = field(default_factory=dict)
    attempts: list = field(default_factory=list)

    def observe(self, bucket, outcome, n=1):
        self.buckets.setdefault(bucket,Counter())[outcome] += n

    def predict(self, f, case):
        stats = self.buckets.get(f["bucket"],Counter())
        n = sum(stats.values())
        clean = stats["clean"]
        # Shrink nearest-neighbour fills towards this feed and pair's prior rate.
        plan = case["plan"]
        price = f["ask"] if case["branch"]=="long" else f["bid"]
        coords = (min(f["ticks"]/120,1),f["age_ms"]/5000,f["spread"]/15,
                  min(abs(price-plan["entry"])/plan["risk"],2)/2)
        def distance(row):
            return sum((a-b)**2 for a,b in zip(coords,row[0]))
        near = sorted(self.attempts,key=distance)[:20]
        prior = (sum(y for _,y in self.attempts)+1)/(len(self.attempts)+2)
        support = len(near)
        fill = (sum(y for _,y in near)+5*prior)/(support+5) if support>=10 else None
        veto = n>=100 and upper_bound(clean,n)<0.25
        return dict(**f,windows=n,clean_probability=(clean+1)/(n+2) if n>=100 else None,
                    prior_clean=(sum(s["clean"] for s in self.buckets.values())+1)/
                        (sum(sum(s.values()) for s in self.buckets.values())+2),
                    fill_probability=fill,prior_fill=prior,similar_attempts=support,
                    coords=coords,veto=veto)

    def apply(self,cases,q,cfg):
        for case in cases:
            if case["events"][-1]["state"]!="qualified":
                continue
            f = snapshot(q,case["decision"],cfg)
            if f is None:
                raise ValueError("Qualified case lacks decision quote")
            info = case["quality"] = self.predict(f,case)
            if info["veto"]:
                case["gates"]["execution_quality"] = "LOW_QUOTE_CONTINUITY"
                case["events"][-1] = dict(state="rejected",reason="LOW_QUOTE_CONTINUITY",at=case["decision"])
        return cases
