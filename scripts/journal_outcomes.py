"""Offline discovery of published reasons, guard messages and alert producers."""
import ast
from collections import defaultdict
import re


# Argument positions are specific to these engines. Never scan all uppercase strings,
# which would also collect instruments, direction, indicator and configuration names.
CALLS = {
    "strategy_evaluator": dict(RuleResult=1, result=1, transition=2),
    "strategy_evidence": dict(CurrentState=1),
    "strategy_definitions": dict(error=1),
    "strategy_routes": dict(fail=1),
    "strategy_midnight": {},
    "strategy_evaluation_routes": {},
    "portfolio_engine": dict(event=0, halt=0, cancel=1, reduce=3),
    "portfolio_risk": {},
    "forward_engine": dict(event=0, halt=0, stop=0, cancel=1),
    "markets/portfolio": dict(finish=0, exit_at=1),
    "markets/forward": {},
    "markets/studies": {},
    "markets/broker": {},
    "markets/tickets": {},
    "midnight_detector": dict(trace=3),
    "midnight_adaptive": dict(trace=3),
    "midnight_reference": dict(trace=3),
    **{"midnight_" + name: {} for name in (
        "policy", "execution", "normalized", "cohort", "continuation", "neighbours", "quality", "regime")},
}
RETURNS = {
    "markets/forward": {"eligibility", "apply"},
    "midnight_detector": {"sequential_gate"},
    "midnight_normalized": {"check_volume"},
    "midnight_policy": {"calendar_gate", "plan"},
}
# These paths publish text, including ValueError -> REJECT.reason in the FX simulator.
GUARDS = {
    "portfolio_engine": ({"preview", "control"}, "ValueError", 0),
    "portfolio_risk": ({"size"}, "ValueError", 0),
    "markets/tickets": ({"guard", "validate"}, "check", 1),
    "markets/broker": ({"allow_entry"}, "check", 1),
    "markets/forward": ({"create", "instruct"}, "check", 1),
    "markets/studies": ({"signal", "calculate"}, "check", 1),
    "markets/portfolio": ({"enter", "close", "load_sessions"}, "check", 1),
}


def name(node):
    return getattr(node, "id", None) or getattr(node, "attr", None)


def literals(node):
    """Only literal alternatives, never conditions, message fragments or call inputs."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from literals(node.body)
        yield from literals(node.orelse)
    elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        for value in node.values:
            yield from literals(value)
    elif isinstance(node, ast.Call) and name(node.func) == "next" and len(node.args) == 2:
        yield from literals(node.args[1])


def reason_values(source, tree):
    fields = {"reason"}
    # Only these slots expose execution statuses. The replay signal also uses
    # "status" for the trade direction, which must never count as a reason.
    if source in {"markets/studies", "markets/forward"}:
        fields.add("status")
    if source == "strategy_evaluator":
        fields.add("uncertainty")
    if source.startswith("strategy_"):
        fields.update(("code", "eligibility_reason"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            index = CALLS[source].get(name(node.func))
            if index is not None and index < len(node.args):
                yield node.args[index]
            for kw in node.keywords:
                if kw.arg in fields or (source == "forward_engine" and kw.arg == "status"):
                    yield kw.value
            if (source == "midnight_reference" and isinstance(node.func, ast.Attribute)
                    and name(node.func.value) == "gates" and node.func.attr == "update"):
                yield from (kw.value for kw in node.keywords)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value in fields:
                    yield value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if name(target) in fields or (source == "markets/portfolio" and name(target) == "status"
                                              and isinstance(node.value, ast.Constant)):
                    yield node.value
                elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    for slot, item in zip(target.elts, node.value.elts):
                        if name(slot) in fields:
                            yield item
                elif (source == "midnight_reference" and isinstance(target, ast.Subscript)
                      and name(target.value) == "gates"):
                    yield node.value
                elif source == "midnight_detector" and name(target) == "gates" and isinstance(node.value, ast.List):
                    yield from (pair.elts[1] for pair in node.value.elts if isinstance(pair, ast.Tuple)
                                and len(pair.elts) == 2)
        elif isinstance(node, ast.FunctionDef) and node.name in RETURNS.get(source, ()):
            for ret in ast.walk(node):
                if isinstance(ret, ast.Return):
                    yield ret.value.elts[-1] if isinstance(ret.value, ast.Tuple) and ret.value.elts else ret.value
        elif (source == "midnight_policy" and isinstance(node, ast.For) and isinstance(node.iter, ast.List)
              and isinstance(node.target, ast.Tuple) and name(node.target.elts[-1]) == "reason"):
            yield from (pair.elts[-1] for pair in node.iter.elts if isinstance(pair, ast.Tuple) and pair.elts)


def reason_codes(source, tree):
    return sorted({code for value in reason_values(source, tree) for code in literals(value)
                   if code not in {"PASS", "BUY", "SELL"} and re.fullmatch("[A-Z][A-Z_0-9]+", code)})


def guard_messages(source, tree):
    if source not in GUARDS:
        return []
    functions, call, index = GUARDS[source]
    return sorted({message for fn in ast.walk(tree)
                   if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in functions
                   for node in ast.walk(fn) if isinstance(node, ast.Call)
                   and name(node.func) == call and len(node.args) > index
                   for message in literals(node.args[index])})


def notices(app, schema):
    """Group SQL-triggered and Python notices by kind, including event filters."""
    sources, events = defaultdict(set), defaultdict(dict)
    for trigger in re.findall(r"CREATE TRIGGER\b.*?\bEND;", schema, re.S | re.I):
        match = re.search(r"INSERT INTO lab_notices\(kind,reference,message\)\s+VALUES\('(\w+)'", trigger)
        if match:
            kind = match[1]
            sources[kind].add("db")
            condition = re.search(r"WHEN NEW.kind IN \((.*?)\)", trigger)
            if condition:
                events[kind].update(dict.fromkeys(re.findall(r"'(\w+)'", condition[1]), "db"))
    for path in app.rglob("*.py"):
        content = path.read_text(encoding="utf-8-sig")
        if "notify" not in content:
            continue
        source = path.relative_to(app).with_suffix("").as_posix()
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and name(node.func) == "notify" and len(node.args) > 1:
                for kind in literals(node.args[1]):
                    sources[kind].add(source)
            if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
                continue
            test = node.test
            if not (isinstance(test.left, ast.Subscript) and getattr(test.left.slice, "value", None) == "kind"
                    and len(test.ops) == 1 and isinstance(test.ops[0], ast.In)
                    and isinstance(test.comparators[0], (ast.Set, ast.List, ast.Tuple))):
                continue
            for stmt in node.body:
                if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                        and name(stmt.value.func) == "notify" and len(stmt.value.args) > 1):
                    for kind in literals(stmt.value.args[1]):
                        events[kind].update({v: source for item in test.comparators[0].elts for v in literals(item)})
    for kind in sorted(sources):
        yield kind, sorted(sources[kind]), dict(sorted(events[kind].items()))


def outcomes(app, row):
    from research_backend.app import db
    from research_backend.app.markets.desk import Alert

    for source in CALLS:
        tree = ast.parse((app / (source + ".py")).read_text(encoding="utf-8-sig"))
        market = {"markets/tickets": "FX", "markets/studies": "FX and India"}.get(
            source, "India" if source.startswith("markets/") else "FX")
        for code in reason_codes(source, tree):
            yield row("outcome." + source.replace("/", ".") + "." + code.lower(), source, code, market=market)
        for message in guard_messages(source, tree):
            slug = re.sub("[^a-z0-9]+", "_", message.lower()).strip("_")
            yield row("guard." + source.replace("/", ".") + "." + slug, source, message,
                      {"kind": "validation_message"}, market=market)

    for kind, producers, events in notices(app, db.SCHEMA):
        yield row("alert.notice." + kind.lower(), producers[0], kind,
                  dict(producers=producers, events=list(events)), market="FX and India" if kind == "OPERATIONS" else "FX")
        for event, source in events.items():
            yield row(f"alert.event.{kind.lower()}.{event.lower()}", source,
                      f"{kind} · {event}", dict(notice=kind, event=event))
    edge = Alert.model_json_schema()["properties"]["edge"]["pattern"]
    if not re.fullmatch(r"\^\([A-Z_]+(?:\|[A-Z_]+)*\)\$", edge):
        raise ValueError("Review connected price alert edge schema")
    for direction in edge[2:-2].split("|"):
        yield row("alert.price." + direction.lower(), "markets/desk", direction, {"pattern": edge}, market="FX and India")

    # These signals have no common registration table or notice kind.
    for key, source, label, market in (
        ("smt_confirmed", "smt_history", "SMT confirmation", "FX"),
        ("daily_crossing", "markets/daily_workspace", "Daily close crosses a level", "FX and India"),
        ("midpoint_gap", "markets/quote_routing", "Midpoint gap above threshold", "FX and India"),
        ("deterioration", "markets/validation", "Paper performance deterioration", "India"),
    ):
        yield row("alert." + key, source, label, {"discovery": "curated"}, market=market)
