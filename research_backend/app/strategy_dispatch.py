"""Causal strategy evaluation only. No ledger references, order callbacks or database access."""
from dataclasses import asdict, dataclass
import json

from . import paper_baselines, strategy_arbitration
from .paper_baselines import signal as _pinned_signal
from .evaluation_pool import Task
from .markets.contracts import canonical, digest

POLICY = "M1_PAPER_V1"
REQUIRED = ("venue","symbol","identity","tick_size")
FAILURES = {"TIMEOUT","ERROR","INVALID_RESULT","CLOSED","OVERLOADED","DEPENDENCY_FAILED"}


@dataclass(frozen=True)
class Rule:
    version: str
    priority: int = 100
    # Additional variants are available for controlled study. No caller-provided executable code.
    max_spread: int | None = None
    min_move: int | None = None
    peer: str | None = None
    enabled: bool = True


def evidence(view):
    """Exclude elapsed age but retain every input to the calculation and quote identity."""
    data = view["assessment"]
    item = view["item"]
    return digest([POLICY, view["registry_id"], item["identity"], item["mapping_version"], item["provider"],
                   view["pin"], data["frame"], data["lookback"], data["primary"]["last_close_ms"],
                   data["bars"], data["features"], view["quote"].model_dump()])


def freeze(view):
    item = {k:view["item"][k] for k in REQUIRED}
    # Copy the complete causally bounded input. It contains neither a database nor a mutable account.
    return dict(item=item,pin=evidence(view),assessment=json.loads(canonical(view["assessment"])))


def _features(raw):
    data = json.loads(raw)
    item, assessment = data["item"],data["assessment"]
    if not assessment["ready"]:
        return dict(status="WARMUP",side=None,reason="NOT_READY")
    config = paper_baselines.definition(item)
    if not paper_baselines._aligned(item,assessment,config["lookback"]):
        return dict(status="UNAVAILABLE",side=None,reason="INVALID_CUT")
    side = paper_baselines.signal(item,assessment)
    return dict(status="SIGNAL" if side else "NO_SIGNAL",side=side,reason=None,
                spread=assessment["features"]["spread"],move=assessment["features"]["bid_change"])


def _valid(value, cut, template):
    if value["status"] not in ("SIGNAL","NO_SIGNAL"):
        return value in (dict(status="WARMUP",side=None,reason="NOT_READY"),
                         dict(status="UNAVAILABLE",side=None,reason="INVALID_CUT"))
    features = cut["assessment"]["features"]
    side = value["side"]
    return (value["reason"] is None and
            (side in template["directions"] if value["status"]=="SIGNAL" else side is None)
            and type(value["spread"]) is int and value["spread"] == features["spread"]
            and type(value["move"]) is int and value["move"] == features["bid_change"])


def _test(rule, base, peer, values):
    result = values[base]
    if result["status"] not in ("SIGNAL","NO_SIGNAL"):
        return result
    if peer is not None and values[peer]["status"] not in ("SIGNAL","NO_SIGNAL"):
        return dict(status="UNAVAILABLE",side=None,reason="PEER_UNAVAILABLE")
    side = result["side"]
    if not side:
        return result
    if rule.max_spread is not None and result["spread"]>rule.max_spread:
        return dict(status="NO_SIGNAL",side=None,reason="SPREAD_FILTER")
    if rule.min_move is not None and abs(result["move"]) < rule.min_move:
        return dict(status="NO_SIGNAL",side=None,reason="MOVE_FILTER")
    if peer is not None and values[peer]["move"]*(1 if side=="BUY" else -1)<=0:
        return dict(status="NO_SIGNAL",side=None,reason="PEER_FILTER")
    return dict(status="SIGNAL",side=side,reason=None)


def evaluate(pool, cuts, approved, *, timeout_ms=150):
    """Fan out over identical frozen inputs, never over mutable provider sessions."""
    if len(cuts)>4 or sum(len(rules) for rules in approved.values())>64 or set(approved)!=set(cuts):
        raise ValueError("Invalid observation or evaluation budget")
    tasks, sources, stamps, templates = {}, {}, {}, {}
    for identity in sorted(cuts):
        cut = cuts[identity]
        if cut["item"]["identity"] != identity:
            raise ValueError("Invalid identity")
        raw = canonical(cut)
        stamp = cut["assessment"]["primary"]["last_close_ms"]
        if type(stamp) is not int or stamp<=0:
            raise ValueError("Missing completed candle")
        base = digest([POLICY,identity,cut["pin"],stamp])
        sources[identity],stamps[identity] = base,stamp
        templates[identity] = paper_baselines.definition(cut["item"])
        tasks[base] = Task(base,(),lambda _,raw=raw:_features(raw))
    tickets = []
    for identity in sorted(approved):
        base = sources[identity]
        for rule in approved[identity]:
            terms = asdict(rule)
            definition = digest([templates[identity], {k:terms[k] for k in ("max_spread","min_move","peer")}])
            row = dict(identity=identity,definition=definition,version=rule.version,
                       cutoff_ms=stamps[identity],priority=rule.priority,side=None,reason=None)
            peer = sources.get(rule.peer)
            job = None
            if not rule.enabled:
                row.update(status="EXCLUDED",reason="DISABLED")
            elif rule.peer is not None and (not peer or rule.peer==identity or stamps[rule.peer]!=stamps[identity]
                    or cuts[rule.peer]["assessment"]["at_ms"]!=cuts[identity]["assessment"]["at_ms"]):
                row.update(status="UNAVAILABLE",reason="PEER_MISALIGNED")
            else:
                job = digest([definition,base,peer])
                if job not in tasks:
                    deps = (base,peer) if peer else (base,)
                    tasks[job] = Task(job,deps,lambda values,r=rule,b=base,p=peer:_test(r,b,p,values))
            tickets.append((row,job,base,peer,rule))
    output = pool.evaluate(list(tasks.values()),timeout_ms=timeout_ms)
    rows = []
    for row,job,base,peer,rule in tickets:
        if job is not None:
            keys = [k for k in (base,peer,job) if k]
            code = next((output.get(k,{}).get("status","INVALID_RESULT") for k in keys
                         if output.get(k,{}).get("status")!="OK"),"OK")
            code = None if code == "OK" else code if code in FAILURES else "INVALID_RESULT"
            if not code:
                deps = [row["identity"]] + ([rule.peer] if peer else [])
                values = {k:output[k]["value"] for k in keys}
                if (not all(_valid(values[sources[i]],cuts[i],templates[i]) for i in deps)
                        or values[job]!=_test(rule,base,peer,values)):
                    code = "INVALID_RESULT"
            if code:
                row.update(status=code,side=None,reason=code)
            else:
                value = output[job]["value"]
                row.update({k:value[k] for k in ("status","side","reason")})
        rows.append(row)
    result = strategy_arbitration.decide(rows)
    result.update(policy=POLICY,calculations=len(tasks),features=len(sources),
                  pins={k:cuts[k]["pin"] for k in sorted(cuts)})
    return dict(result,receipt=digest(result))


def configured(pool, views):
    """Only immutable session-pinned baseline bindings enter this release's paper path."""
    cuts = {k:freeze(view) for k,view in views.items()}
    approved = {k:[Rule(paper_baselines.definition(cut["item"])["id"])] for k,cut in cuts.items()}
    return evaluate(pool,cuts,approved)


def validated(batch, views):
    """Rebuild the entire authorised roster and ranking before handing anything to a writer."""
    rows = []
    for identity,view in sorted(views.items()):
        template = paper_baselines.definition(view["item"])
        member, = batch["decisions"][identity]["members"]
        status,side,reason = (member[k] for k in ("status","side","reason"))
        # Independent gate only for actionable native templates, before opening the writer.
        # These closed rules inspect exactly three or seven bars and accept no worker callback.
        if status=="SIGNAL" and _pinned_signal(view["item"],view["assessment"])!=side:
            raise ValueError("Signal contradicts sealed bars")
        if not ((status=="SIGNAL" and side in template["directions"] and reason is None)
                or (status=="NO_SIGNAL" and side is None and reason is None)
                or (status in FAILURES and side is None and reason==status)
                or (status=="UNAVAILABLE" and side is None and reason=="INVALID_CUT")):
            raise ValueError("Invalid comparison")
        rows.append(dict(identity=identity,version=template["id"],priority=100,
                         definition=digest([template,dict(max_spread=None,min_move=None,peer=None)]),
                         cutoff_ms=view["assessment"]["primary"]["last_close_ms"],
                         status=status,side=side,reason=reason))
    expected = strategy_arbitration.decide(rows)
    expected.update(policy=POLICY,calculations=2*len(views),features=len(views),
                    pins={k:evidence(view) for k,view in views.items()})
    expected["receipt"] = digest(expected)
    if canonical(batch)!=canonical(expected):
        raise ValueError("Invalid evaluation receipt")
    return expected
