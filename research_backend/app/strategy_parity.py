"""Read-only, reproducible parity receipts for synthetic strategy examples."""
from hashlib import sha256
import json
from pathlib import Path
import re

from fastapi import APIRouter, HTTPException

from . import strategy_compat
from .markets.contracts import canonical, digest
from .markets.instrument_registry import RegistryRoute

router = APIRouter(prefix="/strategies", route_class=RegistryRoute)
ROOT = Path(__file__).parent
INDEX = ROOT / "parity_examples.jsonl"
EXTRA = """strategy_compat.py strategy_compat_families.py strategy_compat_fx.py strategy_parity.py
    portfolio_engine.py recording_engine.py indicator_engine.py arrival_policy.py
    midnight_live.py midnight_monitor.py midnight_policy.py
    ../../scripts/midnight_strategy_fixture.py ../../scripts/midnight_backtest.py""".split()
GROUPS = ("cash","builder","midnight","crt","daily")


def implementation():
    hashes = strategy_compat._codes()
    sources = {name:hashes[name] for name in GROUPS}
    if not all(sources.values()):
        raise ValueError("Incomplete strategy engine")
    sources.update({p.name:sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                    for p in [*(ROOT/name for name in EXTRA),*ROOT.glob("parity_*.py")]})
    return digest(sources)


def _validate(row):
    if not re.fullmatch("[0-9a-f]{64}",row["inputs"]) or not row["case"]:
        raise ValueError("Invalid input receipt")
    for path in ("history","stream"):
        result = row[path]
        t, price, at, scale = (result[k] for k in ("decision_ms","price","fill_ms","scale"))
        if (type(t) is not int or t <= 0 or type(scale) is not int or scale <= 0
                or not result["decision"] or not result["reason"] or (at is None)!=(price is None)
                or at is not None and (type(at) is not int or at <= t or type(price) is not int or price <= 0
                                       or result["decision"] not in ("BUY","SELL"))):
            raise ValueError("Invalid clock or fill in "+row["ref"]+" "+row["case"])
        activation, outcome, exit_ms = (result.get(k) for k in ("activation_ms","outcome_ms","exit_ms"))
        if ((activation is not None and (activation < t or at is not None and activation > at))
                or (outcome is not None and outcome < (at or t))
                or (exit_ms is not None and (at is None or exit_ms < at))):
            raise ValueError("Invalid event sequence in "+row["ref"])


def build():
    """Only the offline verification script imports the replay engines."""
    from . import parity_builder, parity_cash, parity_crt, parity_daily, parity_midnight
    from . import strategy_compat_families as families, strategy_compat_fx as fx

    pin = implementation()
    codes = strategy_compat._codes()
    templates = {s["source_ref"]:strategy_compat._card(codes,s) for s in (*families.builtins(),*fx.builtins())}
    reports = {}
    for module in (parity_builder,parity_cash,parity_crt,parity_daily,parity_midnight):
        for row in module.verify():
            _validate(row)
            ref = row["ref"]
            key = (ref,row["case"])
            if key in reports or ref not in templates:
                raise ValueError(f"Duplicate or unknown parity case {key}")
            if canonical(row["history"]) != canonical(row["stream"]):
                raise ValueError(f"Replay mismatch at {key}")
            card = templates[ref]
            body = dict(row,title=card["title"],contract=card["contract_digest"],implementation=pin)
            reports[key] = dict(body,receipt=digest(body))
    return [reports[key] for key in sorted(reports)]


def encode(rows):
    header = dict(version=1,mode="SYNTHETIC",order_authority=False,root=digest(rows))
    return "".join(canonical(row)+"\n" for row in [header,*rows])


def load():
    header,*rows = [json.loads(line) for line in INDEX.read_text(encoding="utf-8").splitlines()]
    if not rows or header != dict(version=1,mode="SYNTHETIC",order_authority=False,root=digest(rows)):
        raise ValueError("Report integrity failure")
    current = implementation()
    for row in rows:
        _validate(row)
        if (row["receipt"] != digest({k:v for k,v in row.items() if k!="receipt"})
                or canonical(row["history"]) != canonical(row["stream"]) or row["implementation"] != current):
            raise ValueError("Receipt mismatch")
    return dict(header,items=rows,implementation=current)


@router.get("/parity")
def report():
    try:
        return load()
    except (OSError,KeyError,ValueError,TypeError,AttributeError):
        raise HTTPException(409,"Replay evidence is missing, changed or out of date. Recheck this release.") from None
