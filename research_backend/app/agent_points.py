"""Private, bounded projection of prior shadow comparisons by candidate and instrument."""
from . import candidate_trials as trials, shadow_review, study_evidence as store
from .markets.contracts import check, digest

CURSOR = store.PREFIX+"point-cursor"
PREFIX = store.PREFIX+"points/"
MAX_HISTORY = 2048
BUCKET_MS = 30*60000


def signature(row):
    s = row["sample"]
    return digest(["RISK_BPS_V1",row["implementation"],s["cut"]["item"]["identity"],s["mapping"],
                   s["min_rr_bps"],s["lane"],s["scale"],s["latency_ms"],s["expiry_ms"],
                   s["cutoff_before_ms"],s["close_before_ms"],s["shadow"]["version"]])


def _units(value,risk):
    if type(value) is not int or risk<=0:
        return None
    # Floor, including losses. Never round a small negative observation to zero.
    scaled = value*10000//risk
    return scaled if abs(scaled)<=10**9 else None


def project(key,outcome,trial):
    sample = trial["sample"]
    check(outcome["parent"]==trial["parent"]==sample["parent"] and
          outcome["identity"]==sample["cut"]["item"]["identity"] and
          outcome["decision_ms"]==sample["cut"]["assessment"]["at_ms"] and
          outcome["deadline_ms"]==sample["shadow"]["deadline_ms"]<=outcome["recorded_ms"],
          "Inconsistent shadow chronology",409)
    rows = trial["result"]["trials"]
    baseline, = [t for t in rows if t["role"]=="BASELINE"]
    if baseline["status"]!="SIGNAL":
        return None
    results = outcome["comparisons"]
    check([t["id"] for t in rows]==[c["id"] for c in results],"Inconsistent comparison set",409)
    plan = outcome["plan"]
    entry = outcome["outcome"].get("entry")
    risk = abs(entry-plan["stop"])+plan["cost"] if plan and entry is not None else 0
    realized = _units(outcome["outcome"]["net"],risk)
    alternatives = {}
    for t,c in zip(rows,results):
        if t["role"] in ("NO_ACTION","REJECTED"):
            continue
        traded = t["status"]=="SIGNAL" and realized is not None
        check(not traded or t["side"]==baseline["side"] and c["net"]==outcome["outcome"]["net"],
              "Inconsistent comparison result",409)
        alternatives[t["id"]] = dict(net_bps=realized if traded else 0 if t["status"]=="NO_SIGNAL" else None,
                                      traded=traded)
    return dict(order_authority=False,source=key,signature=signature(trial),resolver=outcome["code"],
                identity=outcome["identity"],parent=outcome["parent"],session=outcome["session"],
                decision_ms=outcome["decision_ms"],deadline_ms=outcome["deadline_ms"],
                recorded_ms=outcome["recorded_ms"],baseline_bps=realized,alternatives=alternatives)


def consume(conn):
    previous = store.policy(conn,CURSOR)
    rows = store.scan(conn,shadow_review.KIND,anchor=previous,limit=12)
    values = []
    for key,raw in rows:
        outcome = store.read(key,shadow_review.KIND,raw)
        trial = store.one(conn,trials.KIND,outcome["source"])
        point = project(key,outcome,trial)
        if point:
            values.append(point)
    return previous,rows[-1][0] if rows else previous,values


def advance(stopping):
    from . import db
    with db.transaction() as conn:
        conn.execute("BEGIN")
        before,after,values = consume(conn)
    if before==after or stopping():
        return False
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if before!=store.policy(conn,CURSOR) or stopping():
            return False
        for value in values:
            # Select the first observation in a fixed half-hour bin without looking at
            # its outcome. Keep all unfiltered observations in the original shadow log.
            bucket = store.PREFIX+"bucket/"+digest([value["signature"],value["resolver"],
                                                   value["decision_ms"]//BUCKET_MS])
            if store.policy(conn,bucket) is None:
                pin = store.append(conn,PREFIX+value["signature"],value["recorded_ms"],value)
                store.point(conn,bucket,pin)
        store.point(conn,CURSOR,after)
    return True


def prior(conn,trial,at,code):
    key = trial["sample"]["cut"]["item"]["identity"]
    expected = signature(trial)
    kind = PREFIX+expected
    # Restrict the SQL result itself to the pre-decision window. A later observation cannot
    # displace a prior one from the bounded sample on historical replay.
    data = conn.execute(f"""SELECT id,payload FROM desk_report WHERE kind=? AND created<?
        ORDER BY created DESC,{store.sequence(conn)} DESC LIMIT ?""",(kind,at,MAX_HISTORY)).fetchall()
    selected = []
    for pin,raw in data:
        item = store.read(pin,kind,raw)
        check(item["recorded_ms"]<at and item["identity"]==key,"Future or mismatched evidence",409)
        if item["signature"]==expected and item["resolver"]==code:
            selected.append((pin,item))
    return selected


def reopen(conn,trial,pins,at):
    check(len(pins)<=MAX_HISTORY and len(set(pins))==len(pins),"Invalid selection inputs",409)
    expected = signature(trial)
    kind = PREFIX+expected
    found = {}
    for i in range(0,len(pins),128):
        chunk = pins[i:i+128]
        placeholders = ",".join("?" for _ in chunk)
        for pin,raw in conn.execute(
                f"SELECT id,payload FROM desk_report WHERE kind=? AND id IN ({placeholders})",(kind,*chunk)):
            item = store.read(pin,kind,raw)
            check(item["signature"]==expected and item["recorded_ms"]<at,"Invalid selection point",409)
            found[pin] = item
    check(len(found)==len(pins),"Incomplete selection history",409)
    return [(pin,found[pin]) for pin in pins]


def series(rows,trial_id):
    result = []
    for _,row in rows:
        choice = row["alternatives"].get(trial_id)
        if choice is None:
            # A changed peer cannot stand in for evidence about the required peer.
            choice = dict(traded=False,net_bps=None)
        result.append(dict(choice,**{k:row[k] for k in
            ("parent","session","decision_ms","deadline_ms","recorded_ms","baseline_bps")}))
    return result
