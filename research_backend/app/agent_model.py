"""Opt-in historical model decisions. No order tools or brokerage state."""
import json
import os
import re
import tempfile
import time
from threading import Lock

import httpx
from fastapi import HTTPException

from . import agent_forex, agent_india, config
from .agent_replay import MINUTE
from .markets import providers
from .markets.contracts import canonical, check, digest

LOCAL = "http://127.0.0.1:11434/api"
MAX_CALLS = 20
RUNNING = Lock()
SCHEMA = {"type":"object", "properties":{
    "action":{"type":"string","enum":["SKIP","QUICK","RANGE"]},
    "reason":{"type":"string"}},
    "required":["action","reason"],"additionalProperties":False}
VERSION = 4
PROMPT = """Choose a paper simulation using only the supplied completed bars. Return JSON action and a brief reason
under 150 characters. The action is SKIP, QUICK or RANGE.
Decide from the balance of estimated reward, costs, recent directional momentum and target reach.
RANGE is a continuation attempt. QUICK takes a smaller gross gain. SKIP declines the trade.
Prices are expressed in round-trip cost units. The latest candle is last. Positive favors the proposed side.
Hits count completed holding windows out of four. State the strongest evidence. Do not invent figures."""
POLICIES = (agent_india,agent_forex)


def policy(venue):
    check(venue in ("NSE","BSE","FX"), "Unsupported market", 422)
    return agent_forex if venue == "FX" else agent_india


def _agents(scope):
    if scope == "ALL":
        return POLICIES
    return (agent_india if scope == "INDIA" else policy(scope),)


def _key():
    return providers.env("OPENAI_API_KEY")


def _name(provider, agent=None):
    key = "OLLAMA_MODEL" if provider == "ollama" else "OPENAI_MODEL"
    name = (providers.env(agent.KEY+"_"+key) if agent else "") or providers.env(key)
    if provider == "ollama":
        return name if re.fullmatch(r"[\w./:-]+", name) and "cloud" not in name.lower() else ""
    name = name or "gpt-4.1-mini"
    return name if re.fullmatch(r"gpt-[a-zA-Z0-9.-]+", name) else ""


def status():
    models = None
    try:
        with httpx.Client(trust_env=False, timeout=2) as client:
            response = client.get(LOCAL+"/tags")
            response.raise_for_status()
            models = {row["name"] for row in response.json()["models"]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass

    def service(agent=None):
        name, gpt = _name("ollama",agent), _name("openai",agent)
        state = "Not configured" if not name else "Offline"
        if name and models is not None:
            state = "Ready" if name in models or name+":latest" in models else "Model missing"
        return dict(ollama=dict(model=name,state=state),
                    openai=dict(model=gpt,state="Configured" if gpt and _key() else "Not configured"))
    return dict(**service(), agents={a.KEY:service(a) for a in POLICIES},
                limit=MAX_CALLS, order_authority=False)


def _snapshot(rows, cash, forex, scope, version=VERSION):
    # Session IDs cover the bars. The comparison also binds derived evidence,
    # including participation, spread, and timeframe context.
    inputs = [(row["id"],row.get("adaptive")) for row in rows]
    if version >= 4:
        if scope == "FX":
            cash = None
        elif scope != "ALL":
            forex = None
    key = digest([f"model-replay-v{version}",scope,cash,forex,inputs])
    return config.MARKET_DIR/"model-replay"/(key+".json")


def save(rows, cash, forex, scope, provider):
    path = _snapshot(rows,cash,forex,scope)
    path.parent.mkdir(parents=True,exist_ok=True)
    agents = {a.KEY:_name(provider,a) for a in _agents(scope)}
    data = dict(key=path.stem, version=VERSION, provider=provider, agents=agents,
                model=" / ".join(dict.fromkeys(agents.values())),
                saved_at=time.time_ns()//1_000_000, schedules={row["id"]:row["model"] for row in rows},
                order_authority=False)
    payload = canonical(dict(data, digest=digest(data))).encode("utf-8")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.stem + ".", suffix=".tmp", delete=False) as handle:
            tmp_path = handle.name
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return data


def saved(rows, cash, forex, scope, version=VERSION):
    path = _snapshot(rows,cash,forex,scope,version)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    signature = data.pop("digest",None)
    check(signature == digest(data) and data["key"] == path.stem and data["order_authority"] is False
          and data.get("version",1) == version,
          "Saved model replay failed verification",409)
    return data


def evidence(session, i, side, key, proof, quantity):
    """Send normalized measurements through this close, excluding accounts and outcomes."""
    agent = policy(session["venue"])
    bars = session["bars"]
    horizon = agent.HORIZON
    start = i+1-4*horizon
    check(start >= 0 and bars[i][0]-bars[start][0] == (4*horizon-1)*MINUTE,
          "Incomplete model context",409)
    sign = 1 if side == "BUY" else -1
    unit = quantity*100//session["scale"]
    cost = max(unit,proof["estimate"])
    targets = agent.targets(proof,unit)
    windows = [[sign*(b[4]-bars[j][1])*unit for b in bars[j:j+horizon]]
               for j in range(start,i+1,horizon)]
    peaks = [max(moves) for moves in windows]
    facts = dict(market="forex" if agent is agent_forex else "India equity",
                 side=side, pair=key, agreement=proof["support"],
                 candle_moves=[round(sign*(b[4]-b[1])*unit/cost,3) for b in bars[i-4:i+1]],
                 impulse=round(proof["impulse"]*unit/cost,3),
                 median_range=round(proof["typical_range"]*unit/cost,3),
                 breakout=round(proof["clearance"]/cost,3),
                 estimated_net=round(proof["expected_net"]/cost,3),
                 quick_gross=round(targets["QUICK"]/cost,3),range_gross=round(targets["RANGE"]/cost,3),
                 zero_cost_override=proof["estimate"]==0,
                 move_pct_of_typical_5m=round(100*proof["impulse"]/proof["typical_range"],1),
                 quick_hits=sum(p>=targets["QUICK"] for p in peaks),
                 range_hits=sum(p>=targets["RANGE"] for p in peaks),
                 estimated_gross=round((proof["expected_net"]+proof["estimate"])/cost,3))
    agent.measure(facts,proof,targets,windows,bars,i,unit)
    return facts,targets


def infer(client, provider, model, facts, *, allow_range=True):
    agent = agent_forex if facts["market"]=="forex" else agent_india
    prompt = agent.instructions(PROMPT,facts)
    schema = SCHEMA
    if not allow_range:
        prompt += " Range is unavailable because the forecast and recent closes do not support it. Choose QUICK or SKIP."
        schema = {**SCHEMA, "properties":{**SCHEMA["properties"],"action":{"type":"string","enum":["SKIP","QUICK"]}}}
    message = json.dumps(facts, allow_nan=False)
    try:
        if provider == "ollama":
            result = client.post(LOCAL+"/chat", json=dict(model=model, stream=False, format=schema,
                messages=[dict(role="system",content=prompt),dict(role="user",content=message)],
                options=dict(temperature=0, num_predict=240)))
            result.raise_for_status()
            body = result.json()
            if not body["done"] or body.get("done_reason") == "length":
                raise ValueError
            raw = body["message"]["content"]
        else:
            result = client.post("https://api.openai.com/v1/responses",
                headers={"Authorization":"Bearer "+_key()},
                json=dict(model=model, store=False, instructions=prompt, input=message, max_output_tokens=600,
                          text={"format":{"type":"json_schema","name":"replay_decision","strict":True,"schema":schema}}))
            result.raise_for_status()
            body = result.json()
            if body["status"] != "completed":
                raise ValueError
            raw, = [part["text"] for item in body["output"] if item["type"]=="message"
                    for part in item["content"] if part["type"]=="output_text"]
        verdict = json.loads(raw)
        if (not isinstance(verdict,dict) or set(verdict) != {"action","reason"}
                or verdict["action"] not in schema["properties"]["action"]["enum"]
                or not isinstance(verdict["reason"],str) or not 1 <= len(verdict["reason"].strip()) <= 320):
            raise ValueError
        return verdict
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "Model unavailable or invalid decision. No model replay was produced.") from None


def decision_engine(client, provider):
    check(provider in ("ollama","openai") and (provider=="ollama" or _key()),
          "Configure this provider on the backend first.",503)
    count = 0

    def decide(session, i, side, key, proof, quantity):
        nonlocal count
        check(count < MAX_CALLS, "Model call limit reached. Choose a narrower market.", 409)
        agent = policy(session['venue'])
        model = _name(provider,agent)
        check(model, f'Configure the {agent.NAME} model on the backend first.',503)
        count += 1
        facts, targets = evidence(session,i,side,key,proof,quantity)
        verdict = infer(client,provider,model,facts,allow_range="RANGE" in targets)
        review = {k:facts[k] for k in ("move_pct_of_typical_5m","quick_hits","range_hits",
                                      *agent.REVIEW) if k in facts}
        if facts.get("recent_same_side_decline"):
            review.update(declined_at=proof["recent_decline"], original_target=proof["gross_target"],
                          protective_target=targets["RANGE"])
        review["range_available"] = "RANGE" in targets
        return dict(agent=agent.KEY, provider=provider, model=model, target=targets.get(verdict["action"]), review=review, **verdict)
    return decide
