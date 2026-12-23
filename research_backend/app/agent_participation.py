"""Historical market participation checks at completed minute boundaries."""
from datetime import date, timedelta
import json
from statistics import median

from . import config
from .agent_replay import MINUTE
from .markets.contracts import check, digest

SECTORS = {
    "INFY": ("^CNXIT","Nifty IT"), "TCS": ("^CNXIT","Nifty IT"),
    "RELIANCE": ("^CNXENERGY","Nifty Energy"),
    "HDFCBANK": ("^NSEBANK","Nifty Bank"), "SBIN": ("^NSEBANK","Nifty Bank"),
    "ICICIBANK": ("^NSEBANK","Nifty Bank"), "ITC": ("^CNXFMCG","Nifty FMCG"),
    "MARUTI": ("^CNXAUTO","Nifty Auto"),
    "LT": ("^CNXINFRA","Nifty Infrastructure"), "BHARTIARTL": ("^CNXINFRA","Nifty Infrastructure"),
}


def _points(ticker, day, opening):
    path = config.MARKET_DIR/"replay-participation"/ticker/(day.isoformat()+".json")
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    signature = doc.pop("digest", None)
    check(signature == digest(doc) and doc["day"] == day.isoformat() and doc["ticker"] == ticker,
          "Mismatched participation evidence", 409)
    values = {}
    for t, value in doc["points"]:
        check(type(t) is int and t not in values and 0 <= t-opening < 375*MINUTE
              and (t-opening)%MINUTE == 0 and type(value) is int and value >= int(ticker.startswith("^")),
              "Invalid participation sample", 409)
        values[t-opening] = value
    return values


def context(session):
    """Use same-clock history, keeping broker and legacy Yahoo evidence separate."""
    from .markets import research_inputs
    if session["provider"] in research_inputs.BROKERS:
        return research_inputs.participation(session)
    if session["symbol"] not in SECTORS or session["provider"] != "YAHOO":
        return None
    index, name = SECTORS[session["symbol"]]
    listing = session["symbol"]+{"NSE":".NS","BSE":".BO"}[session["venue"]]
    day = date.fromisoformat(session["day"])
    opening = session["start"]
    sector = _points(index, day, opening)
    volumes = []
    for offset in range(1,10):
        prior = day-timedelta(days=offset)
        if prior.weekday() >= 5:
            continue
        points = _points(listing, prior, opening-offset*86400000)
        if points:
            volumes.append(points)
        if len(volumes) == 5:
            break
    if not sector or len(volumes) < 5:
        return None
    return name, sector, volumes


def cash(session, i, proof, quantity, evidence):
    """Run after the VWAP check, which requires a contiguous cash prefix."""
    if not evidence:
        return "participation_missing"
    name, sector, volumes = evidence
    bars = session["bars"]
    t = bars[i][0]-session["start"]
    if any(t-k*MINUTE not in sector for k in range(16)):
        return "sector_gap"
    previous, current = bars[i-15][4], bars[i][4]
    before, now = sector[t-15*MINUTE], sector[t]
    proof.update(sector=name, excess_bps=10000*(current/previous-now/before))
    weak = current*before <= now*previous
    window = [t-k*MINUTE for k in range(5)]
    if any(u not in v for v in volumes for u in window):
        return "sector_weak" if weak else "volume_gap"
    normal = median(sum(v[u] for u in window) for v in volumes)
    if normal <= 0:
        return "sector_weak" if weak else "volume_gap"
    recent = bars[i-4:i+1]
    volume = sum(b[5] for b in recent)
    # Close times traded volume approximates rupee turnover. No depth is inferred.
    turnover = median(b[4]*b[5] for b in recent)
    minimum = min(b[5] for b in recent)
    proof.update(rvol=volume/normal, turnover=turnover,
                 participation=100*quantity/minimum if minimum else None)
    if weak:
        return "sector_weak"
    if 5*volume < 6*normal:
        return "low_rvol"
    if turnover < 1_000_000*session["scale"] or 100*quantity > minimum:
        return "liquidity"


def clearance(session, proof, quantity, *, adaptive=False):
    distance = abs(proof["close"]-proof["edge"])
    proof["clearance"] = distance*quantity*100//session["scale"]
    if adaptive and session["venue"] != "FX":
        if 2*proof["clearance"] < proof["estimate"]:
            return "half_clearance"
    elif proof["clearance"] < proof["estimate"]:
        return "clearance"
