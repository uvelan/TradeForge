"""Prospective, fixed-rule review. No parameter fitting, order access or change authority."""
import asyncio
import json
from hashlib import sha256
from pathlib import Path

from .worker_lifecycle import owned_thread
from . import agent_points, candidate_trials as trials, db, paper_desk, paper_goals, paper_ledger
from . import paper_session, shadow_review as shadow, study_evidence as store, walk_forward as walk
from .markets import providers
from .markets.contracts import check, digest

ROOT = store.PREFIX+"walk/"
KIND, REGISTER, STEP, CURSOR = (ROOT+k for k in ("report","protocol","sample","cursor"))
SESSIONS, CAP, TRIALS = 150, 12, 13


def implementation():
    from . import walk_points, paper_cycle, paper_runtime, paper_budget, paper_orders, paper_activation, activation_rules
    return digest([trials.implementation(),shadow._version(),walk.policy(),
                   [sha256(Path(p).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                    for p in (__file__,walk.__file__,agent_points.__file__,walk_points.__file__,
                              paper_cycle.__file__,paper_runtime.__file__,paper_budget.__file__,
                              paper_orders.__file__,paper_ledger.__file__,paper_session.__file__,
                              paper_goals.__file__,paper_desk.__file__,paper_activation.__file__,
                              activation_rules.__file__)]])


def _name(sample):
    # One outstanding review per issuer, including dual listings.
    return ROOT+"active/"+digest([sample["market"],sample["issuer"]])


def _terms(session):
    return digest({k:v for k,v in session.items() if k not in ("revision","registry_id")})


def _settings(conn,config):
    pools = {}
    for name in sorted(config["pools"]):
        session = paper_session._read(conn,paper_session.PREFIX+name)["config"]
        pools[name] = _terms(session)
    return digest([config["profile"],config["pools"],config["policy"],pools])


def _original(conn,trial):
    """Bind to the actual risk settings and command in force before shadow maturity."""
    kind = paper_session.PREFIX+trial["account"]
    sample = trial["sample"]
    at = sample["cut"]["assessment"]["at_ms"]
    identity = sample["cut"]["item"]["identity"]
    for key,raw in conn.execute("SELECT id,payload FROM desk_report WHERE kind=? AND created=? LIMIT 32",(kind,at)):
        body = json.loads(raw)
        if body.pop("receipt")!=trial["source"]:
            continue
        check(digest([kind,body])==trial["source"] and key==digest([kind,body["command"]]) and
              body["at"]==at and body["study"][identity]==sample and body["mode"]=="PAPER",
              "Original review input changed",409)
        for i,action in enumerate(body["actions"]):
            if (action["action"]=="RESERVE" and action["result"]["status"]=="RESERVED"
                    and action["result"]["reservation"]==sample["reservation"]):
                check(action["data"]["quote"]["identity"]==identity and
                      digest([paper_ledger._record_key(trial["account"]),digest([kind,body["command"],i])])
                      ==sample["reservation"],"Incorrect reservation link",409)
                return _terms(body["config"])
    check(False,"Missing original paper decision",409)


def _register(conn,trial,code,previous,challenger,terms):
    sample = trial["sample"]
    item = sample["cut"]["item"]
    settings = paper_desk.settings(conn)
    if item["identity"] not in settings["pools"].get(trial["account"],[]):
        return
    now = providers.now()
    check(now>=sample["cut"]["assessment"]["at_ms"],"Review clock reversed",409)
    plan = dict(mode="FORWARD",order_authority=False,promotion_authority=False,
                registered_ms=now,session=paper_goals.session_id(item,now),identity=item["identity"],
                venue=item["venue"],symbol=item["symbol"],account=trial["account"],issuer=sample["issuer"],
                challenger=challenger,signature=agent_points.signature(trial),terms=terms,
                implementation=code,settings=_settings(conn,settings),controls=settings["revision"],
                policy=walk.policy(),trials=TRIALS,sessions=SESSIONS,cap=CAP,bucket_ms=agent_points.BUCKET_MS,
                previous=previous)
    key = store.append(conn,REGISTER,now,plan)
    _bind(conn,_name(sample),now,key,previous)


def _bind(conn,name,now,pin,previous):
    store.append(conn,name,now,dict(protocol=pin,previous=previous,order_authority=False))
    store.point(conn,name,pin or "")


def _enroll(plan,last,row):
    """Only identifiers, eligibility and clocks determine admission. Never inspect a return here."""
    at = row["decision_ms"]
    day = row["session"]
    if at<=plan["registered_ms"] or day<=plan["session"]:
        return None
    if last:
        check(day>=last["session"] and at>last["decision_ms"],"Out-of-order review evidence",409)
        if day>last["session"] and last["count"]==plan["sessions"]:
            return "CLOSE"
    if row["original"]!="RESERVED" or not row["reservation"]:
        return None
    bucket = at//plan["bucket_ms"]
    same = last and day==last["session"]
    if same and (last["bucket"]==bucket or last["in_day"]>=plan["cap"]):
        return None
    return dict(session=day,decision_ms=at,bucket=bucket,in_day=last["in_day"]+1 if same else 1,
                count=(last["count"] if last else 0)+(0 if same else 1),order_authority=False)


def _open(conn,name):
    pin = store.policy(conn,name) or None
    markers = store.scan(conn,name,reverse=True,limit=1)
    expected = store.read(markers[0][0],name,markers[0][1])["protocol"] if markers else None
    check(pin==expected,"Missing active review",409)
    if not pin:
        return None,None,None,None
    plan = store.one(conn,REGISTER,pin)
    tail = store.policy(conn,STEP+pin)
    latest = store.scan(conn,STEP+pin,reverse=True,limit=1)
    check(tail==(latest[0][0] if latest else None),"Forward sample head changed",409)
    return pin,plan,tail,store.read(tail,STEP+pin,latest[0][1]) if tail else None


def _samples(conn,pin,plan,tail,stopping=lambda:False):
    check(plan["mode"]=="FORWARD" and plan["trials"]==TRIALS and plan["policy"]==walk.policy()
          and plan["sessions"]==SESSIONS and plan["cap"]==CAP and plan["bucket_ms"]==agent_points.BUCKET_MS
          and plan["promotion_authority"] is False and plan["order_authority"] is False
          and plan["session"]==paper_goals.session_id(plan,plan["registered_ms"]),
          "Invalid preregistered protocol",409)
    result = store.scan(conn,STEP+pin,limit=walk.MAX_POINTS+1)
    check(0<len(result)<=walk.MAX_POINTS and result[-1][0]==tail,"Invalid sealed sample",409)
    last = None
    previous = None
    rows = []
    for marker,raw in result:
        if stopping():
            raise InterruptedError
        step = store.read(marker,STEP+pin,raw)
        check(step["previous"]==previous and step["protocol"]==pin,"Invalid forward chain",409)
        previous = marker
        key = step["source"]
        row = store.one(conn,shadow.KIND,key)
        trial = store.one(conn,trials.KIND,row["source"])
        wanted = _enroll(plan,last,row)
        check(isinstance(wanted,dict) and all(step[k]==v for k,v in wanted.items()) and
              row["identity"]==plan["identity"] and row["account"]==plan["account"] and
              agent_points.signature(trial)==plan["signature"] and _original(conn,trial)==plan["terms"],
              "Forward sample mismatch",409)
        rows.append((key,row,trial))
        last = step
    check(last["count"]==plan["sessions"],"Review window incomplete",409)
    from . import walk_points
    check(walk_points.challenger(rows[0][2])==plan["challenger"],"Changed challenger",409)
    return rows


def _audit(conn,plan,rows):
    account = plan["account"]
    state,head,_,_,commands,_ = paper_ledger._load(conn,paper_ledger._record_key(account))
    latest = paper_session._read(conn,paper_session.PREFIX+account)
    check(state and latest and latest["head"]==head,"Reconcile paper ledger before review",409)
    episodes = {e["reservation"]:e["native_net"] for e in state["episodes"]}
    accepted = {r["reservation"]:(data["quote"]["identity"],data["side"]) for action,data,r in commands.values()
                if action=="RESERVE" and r["status"]=="RESERVED"}
    keys = [r["reservation"] for _,r,_ in rows]
    check(len(keys)==len(set(keys)) and all(accepted.get(r["reservation"])==(plan["identity"],r["side"])
                                           for _,r,_ in rows),
          "Paper reservations do not match",409)
    error = conn.execute("SELECT id FROM desk_report WHERE kind=? AND created>=? LIMIT 1",
                         (trials.ERROR,plan["registered_ms"])).fetchone()
    return dict(head=head,controls=paper_desk.settings(conn)["revision"],study_error=bool(error),
                actual=[episodes.get(k) for k in keys])


def _evaluate(plan,rows,audit,as_of,stopping=lambda:False):
    from . import walk_points
    check(len(rows)==len(audit["actual"]),"Incomplete ledger review",409)
    points = []
    trial_code,shadow_code = trials.implementation(),shadow._version()
    for (key,row,trial),actual in zip(rows,audit["actual"]):
        if stopping():
            raise InterruptedError
        point = walk_points.project(key,row,trial,plan["challenger"]["id"],not audit["study_error"],
                                    trial_code=trial_code,shadow_code=shadow_code)
        if actual is None:
            # A fill failure or an unresolved paper reservation cannot supply a training label.
            point.update(net_bps=None,baseline_bps=None,traded=False)
        points.append(point)
    return walk.validate(points,as_of_ms=as_of,trials=plan["trials"])


def _finish(conn,pin,plan,tail,reason,stopping=lambda:False):
    stamp = providers.now()
    if reason:
        audit = None
        report = walk.validate([],as_of_ms=stamp,trials=plan["trials"])
        report.update(reason=reason,reasons=[reason])
    else:
        rows = _samples(conn,pin,plan,tail,stopping)
        audit = _audit(conn,plan,rows)
        report = _evaluate(plan,rows,audit,stamp,stopping)
    return dict(mode="FORWARD",order_authority=False,promotion_authority=False,protocol=pin,tail=tail,
                at_ms=stamp,symbol=plan["symbol"],venue=plan["venue"],registered_ms=plan["registered_ms"],
                audit=audit,report=report)


def replay(conn,key):
    doc = store.one(conn,KIND,key)
    pin = doc["protocol"]
    plan = store.one(conn,REGISTER,pin)
    check(store.policy(conn,KIND+pin)==key,"Missing sealed comparison",409)
    if plan["implementation"]!=implementation() or not doc["audit"]:
        return doc,None
    rows = _samples(conn,pin,plan,doc["tail"])
    report = _evaluate(plan,rows,doc["audit"],doc["at_ms"])
    check(report==doc["report"],"Forward comparison mismatch",409)
    return doc,True


def _cursor(conn):
    latest = store.scan(conn,CURSOR,reverse=True,limit=1)
    key = store.read(latest[0][0],CURSOR,latest[0][1])["source"] if latest else None
    check(store.policy(conn,CURSOR)==key,"Forward cursor changed",409)
    return key


def advance(stopping=lambda:False):
    """One serialized input per step. Expensive reconciliation runs outside the writer."""
    with db.transaction() as conn:
        conn.execute("BEGIN")
        before = _cursor(conn)
        rows = store.scan(conn,shadow.KIND,anchor=before,limit=1)
        if not rows or stopping():
            return False
        key,raw = rows[0]
        row = store.read(key,shadow.KIND,raw)
        trial = store.one(conn,trials.KIND,row["source"])
        sample = trial["sample"]
        name = _name(sample)
        pin,plan,tail,last = _open(conn,name)
        code = implementation()
        settings = paper_desk.settings(conn)
        eligible = (trial["implementation"]==trials.implementation() and
                    row["code"]==shadow._version() and row["account"] in paper_session.SUPERVISED and
                    row["identity"] in settings["pools"].get(row["account"],[]))
        reserved = row["original"]=="RESERVED" and bool(row["reservation"])
        terms = _original(conn,trial) if eligible and reserved else None
        doc = step = challenger = None
        if plan and row["identity"]==plan["identity"]:
            if (not eligible or plan["implementation"]!=code or plan["settings"]!=_settings(conn,settings)
                    or plan["signature"]!=agent_points.signature(trial) or (terms and terms!=plan["terms"])):
                doc = _finish(conn,pin,plan,tail,"POLICY_CHANGED")
            else:
                step = _enroll(plan,last,row)
                if step=="CLOSE":
                    doc = _finish(conn,pin,plan,tail,None,stopping)
        elif plan and plan["identity"] not in settings["pools"].get(plan["account"],[]):
            doc = _finish(conn,pin,plan,tail,"POLICY_CHANGED")
        if eligible and reserved and (not plan or doc):
            from . import walk_points
            current = paper_session._read(conn,paper_session.PREFIX+trial["account"])
            if terms==_terms(current["config"]):
                challenger = walk_points.challenger(trial)
    if stopping():
        return False
    with db.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if (_cursor(conn)!=before or stopping() or
                paper_desk.settings(conn)["revision"]!=settings["revision"]):
            return False
        check(providers.now()>=row["recorded_ms"],"Review clock reversed",409)
        previous = None
        if doc:
            check(store.policy(conn,KIND+pin) is None,"Protocol already reviewed",409)
            if doc["audit"] and store.policy(conn,paper_ledger._record_key(plan["account"]))!=doc["audit"]["head"]:
                return False
            previous = store.append(conn,KIND,doc["at_ms"],doc)
            store.point(conn,KIND+pin,previous)
            if not challenger:
                _bind(conn,name,providers.now(),None,previous)
        elif step:
            entry = dict(step,source=key,previous=tail,protocol=pin)
            store.point(conn,STEP+pin,store.append(conn,STEP+pin,row["recorded_ms"],entry))
        if challenger:
            _register(conn,trial,code,previous,challenger,terms)
        store.append(conn,CURSOR,row["recorded_ms"],dict(source=key,previous=before,order_authority=False))
        store.point(conn,CURSOR,key)
    return True


class Worker:
    def __init__(self):
        self.health = "WAITING"

    async def run(self,stop):
        while not stop.is_set():
            delay = 3
            try:
                if await owned_thread(advance,stop.is_set):
                    self.health = "RECORDED"
                    delay = .25
                else:
                    self.health = "WAITING"
            except Exception:
                self.health = "CHECK_EVIDENCE"
            try:
                await asyncio.wait_for(stop.wait(),timeout=delay)
            except TimeoutError:
                pass
