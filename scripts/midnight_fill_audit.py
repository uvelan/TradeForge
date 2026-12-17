"""Explain V6 broker differences without passing any post-decision evidence to simulation."""
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
from statistics import median

from research_backend.app.midnight_history import HISTORY
from research_backend.app.midnight_market import Market, NY, stamp
from scripts.midnight_reference_audit import BROKERS, DAY, EXPECTED, run, save


def clock(ms):
    return datetime.fromtimestamp(ms/1000, NY).strftime("%H:%M:%S.%f")[:-3]


def key(c):
    return c["symbol"], c["day"], c["decision"], c["branch"]


def cases(path):
    with (path/"candidates.jsonl").open("rb") as file:
        for line in file:
            if b'"variant":"reference"' in line:
                yield json.loads(line)


def state(c, name):
    return next((e for e in c["events"] if e["state"] == name), None)


def row_for(c, broker):
    checkpoints = c["checkpoints"]
    levels = c["external_levels"]
    return dict(broker=broker, day=c["day"], pair=c["symbol"], side=c["branch"],
                confirmed_NY=clock(c["decision"]*1000), pattern=c["pattern"],
                edge=c["plan"]["entry"], ticks=c["volume"]["value"],
                trailing_median=c["volume"]["median"], slot_median=c["volume"]["slot_median"],
                max_age_ms=max(x["quote"]["age_ms"] for x in checkpoints if x["quote"]),
                max_spread=max(x["quote"]["spread"] for x in checkpoints if x["quote"]),
                stale=any(x["stale"] for x in checkpoints), wide=any(x["wide"] for x in checkpoints),
                d1=levels[0]["status"], h4_17=levels[1]["status"], h4_21=levels[2]["status"],
                **c["gates"], order=bool(state(c,"order")), filled=bool(state(c,"filled")),
                outcome=c["events"][-1].get("reason"), net_R=c["events"][-1].get("net_R"))


def tick_audit(c, broker, market):
    """The later touch is diagnostic only. Never use it to revise a fill."""
    day = date.fromisoformat(c["day"])
    ticks = market.load(day)[0]
    ms = ticks[:,0]
    start = c["decision"]*1000 + 1
    stop = stamp(day,5)*1000
    plan = c["plan"]
    buy = c["branch"] == "long"
    q = ticks[ms.searchsorted(start):ms.searchsorted(stop)]
    touch = q[q[:,2] <= plan["entry"]] if buy else q[q[:,1] >= plan["entry"]]
    event = c["events"][-1]
    row = row_for(c,broker)
    row.update(last_quote_NY="", expires_NY="", next_quote_NY="", gap_ms="",
               first_price_touch_NY=clock(int(touch[0,0])) if len(touch) else "",
               fill_side="ask" if buy else "bid", replay=c["replay"])
    if event.get("reason")=="STALE_QUOTE":
        i = ms.searchsorted(event["ms"])
        last = int(ms[i-1])
        assert last == event["last_quote_ms"] and event["ms"] == last + 5001
        assert not len(touch) or touch[0,0] >= event["ms"]
        row.update(last_quote_NY=clock(last), expires_NY=clock(event["ms"]))
        if i < len(ms):
            row.update(next_quote_NY=clock(int(ms[i])), gap_ms=int(ms[i])-last)
    fill = state(c,"filled")
    if fill:
        assert len(touch) and fill["ms"] == touch[0,0] and fill["side"] == row["fill_side"]
        assert fill["price"] == plan["entry"] and fill["ms"] >= start
    return row


def compare(root):
    run(root, root)
    ledger, shared, quotes, samples = {}, [], [], []
    match = {(pair,side,stamp(DAY)+60*(middle+6)) for pair,side,middle,_,_,_ in EXPECTED}
    for folder, broker in BROKERS.items():
        data = HISTORY/folder
        study = root/folder
        manifest = json.loads((data/"manifest.json").read_bytes())
        markets = {s:Market(data, manifest, s) for s in ("AUDUSD","GBPUSD")}
        with (study/"sessions.jsonl").open("rb") as file:
            shared.append({(r["symbol"],r["day"]) for r in map(json.loads,file)
                           if r["variant"]=="strict" and r["complete"] and not r["unknown_seconds"]})
        prior = {key(c):c for c in cases(data/"comparison-v6")}
        ledger[broker] = {}
        for c in cases(study):
            k = key(c)
            assert k not in ledger[broker]
            ledger[broker][k] = row_for(c,broker)
            old = prior.pop(k)
            assert c["gates"] == old["gates"] and c["id"] == old["id"]
            assert all({k:v for k,v in e.items() if k not in ("last_quote_ms","max_age_ms")} == before
                       for e,before in zip(c["events"],old["events"],strict=True))
            if state(c,"order"):
                assert c["plan"] == old["plan"]
                quotes.append(tick_audit(c, broker, markets[c["symbol"]]))
            if (c["symbol"], c["branch"], c["decision"]) in match:
                samples.append(tick_audit(c,broker,markets[c["symbol"]]))
        assert not prior
    assert len(samples) == 9
    save(root/"orders-ticks.csv",quotes)
    save(root/"screenshot-ticks.csv",samples)
    days = set.intersection(*shared)
    same = set.intersection(*(set(rows) for rows in ledger.values()))
    same = {k for k in same if k[:2] in days}
    matched = [rows[k] for k in sorted(same) for rows in ledger.values()]
    save(root/"same-signals.csv",matched)
    print("Matched sessions",len(days),"matched signals",len(same))
    for flag in ["order","filled"]:
        print(flag,Counter(sum(rows[k][flag] for rows in ledger.values()) for k in same))
    # Attribute orders missing on another feed to its own first blocker.
    # Requiring the same cutoff and direction avoids grouping unrelated trades.
    pairs = []
    attribution = []
    for broker, rows in ledger.items():
        for other, peers in ledger.items():
            if broker == other:
                continue
            outcomes = Counter()
            for k, r in rows.items():
                if k[:2] not in days or not r["order"]:
                    continue
                peer = peers.get(k)
                status = ("NO_MATCHING_PATTERN" if not peer else "FILLED" if peer["filled"]
                          else peer["outcome"])
                outcomes[status] += 1
                pairs.append(dict(broker=broker, compared_to=other, pair=k[0], day=k[1],
                                  decision_NY=clock(k[2]*1000), side=k[3], source_result=r["outcome"],
                                  peer_order=bool(peer and peer["order"]), peer_result=status))
            for reason, count in outcomes.most_common():
                attribution.append(dict(broker=broker, compared_to=other, result=reason, count=count))
    save(root/"cross-broker-orders.csv",pairs)
    save(root/"attribution.csv",attribution)
    funnel = []
    for broker, rows in ledger.items():
        for label, keys in [("common_sessions",[k for k in rows if k[:2] in days]),("same_signals",sorted(same))]:
            selected = [rows[k] for k in keys]
            stat = dict(sample=label, broker=broker, patterns=len(selected),
                        median_ticks=median(x["ticks"] for x in selected),
                        median_peak_spread=median(x["max_spread"] for x in selected))
            for flag in ("stale","wide"):
                stat[flag] = sum(x[flag] for x in selected)
            for source in ("d1","h4_17","h4_21"):
                stat[source+"_missing"] = sum(x[source]=="MISSING_HISTORY" for x in selected)
            for gate in ("calendar","spread","bias","invalidation","volume","displacement","plan"):
                stat[gate+"_failures"] = sum(x[gate]!="PASS" for x in selected)
            for flag in ("order","filled"):
                stat[flag] = sum(x[flag] for x in selected)
            stat["stale_cancels"] = sum(x["outcome"]=="STALE_QUOTE" for x in selected)
            stat["R"] = round(sum(x["net_R"] or 0 for x in selected),6) if stat["filled"] else None
            funnel.append(stat)
            print(stat)
    save(root/"broker-gates.csv",funnel)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    compare(cli.parse_args().root)
