"""Offline TradeForge lab. Optional engines run out of process, never via an HTTP argument."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

from research_backend.app import db
from research_backend.app.markets import history, providers
from research_backend.app.markets import research_lab as lab
from research_backend.app.markets import research_routes as routes
from research_backend.app.markets.company_evidence import public_reference
from research_backend.app.markets.contracts import Session, canonical, check

ROOT = Path(__file__).resolve().parents[1]


def index_file(args):
    path = args.csv
    check(
        public_reference(args.source)
        and path.stat().st_size <= 256000
        and args.sector.strip()
        and args.index.strip(),
        "Provide a public source and dated sector index",
    )
    spec = Session(day=args.day, symbol=args.symbol, venue=args.venue)
    check(args.provider in ("UPSTOX", "KITE_" + spec.venue), "Wrong exchange")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        check(
            next(reader, []) == ["time", "open", "high", "low", "close", "volume"], "Unexpected index columns"
        )
        cutoff = int(spec.bounds[1].timestamp() * 1000)
        check(cutoff <= providers.now(), "Choose a completed day")
        bars = history.normalize(spec, list(reader), cutoff)
    check(len(bars) * 60000 == cutoff - int(spec.bounds[0].timestamp() * 1000), "Incomplete sector session")
    return history.publish(
        spec,
        args.provider,
        "INDEX",
        {"sector": args.sector, "index": args.index, "reference": args.source},
        bars,
        cutoff,
    )["id"]


def engine_inputs(data):
    observations, expected, requests = [], [], {}
    sessions = {i: history.read(i) for i in data["sessions"]}
    spec = lab.Study.model_validate(data["study"])
    check(lab.evaluate(spec, list(sessions.values())) == data, "Snapshot changed. Run a new study", 409)
    for row in data["rows"]:
        t = row.get("trade")
        if not t:
            continue
        symbol = row["symbol"]
        f = row["signal"]
        sign = 1 if t["side"] == "BUY" else -1
        qty = t["quantity"]
        observations.append(
            {
                "at": f["at"],
                "until": t["exit_ms"],
                "symbol": symbol,
                "day": row["day"],
                "x": [f[k] for k in lab.FEATURES] + [sign],
                "y": 10000 * t["net"] / (t["entry"] * qty),
            }
        )
        req = requests.setdefault(symbol, {"symbol": symbol, "orders": {}, "bars": []})
        for key, mult in (("entry", sign), ("exit", -sign)):
            at = t[key + "_ms"]
            check(str(at) not in req["orders"], "Overlapping execution", 409)
            req["orders"][str(at)] = mult * qty
            expected.append([symbol, at, mult * qty, t[key]])
    for s in sorted(sessions.values(), key=lambda v: v["start"]):
        if s["symbol"] in requests:
            requests[s["symbol"]]["bars"].extend(s["bars"])
    return {"venue": spec.venue, "observations": observations, "requests": list(requests.values())}, sorted(
        expected
    )


def worker(cmd, payload):
    result = subprocess.run(
        cmd, input=canonical(payload), capture_output=True, text=True, timeout=600, check=False
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:] or result.stdout[-1000:])
    return json.loads(result.stdout.strip().splitlines()[-1])


def verify(venue, key, python):
    data = routes.read(routes.RUN + venue, key)
    job, expected = engine_inputs(data)
    check(expected, "No simulated trades to compare")
    result = worker([str(python), "-I", str(ROOT / "scripts/research_engines.py")], job)
    lean = worker(
        ["dotnet", str(ROOT / "tools/LeanCheck/bin/Release/net10.0/LeanCheck.dll")], job["requests"]
    )
    checks = {}
    for engine, fills in (("NautilusTrader", result["fills"]), ("LEAN", lean)):
        from collections import Counter

        want = Counter(map(tuple, expected))
        actual = Counter(map(tuple, fills))
        checks[engine] = {
            "matched": want == actual,
            "missing": list((want - actual).elements())[:20],
            "extra": list((actual - want).elements())[:20],
            "fills": len(fills),
        }
    audit = {
        "run": key,
        "orders": len(expected),
        "engines": checks,
        "benchmark": result["benchmark"],
        "nautilus": result["nautilus"],
        "scope": "Raw bar-close fills. Costs and signal logic excluded.",
        "promotion": "BLOCKED",
        "order_authority": False,
    }
    saved = routes.save(routes.AUDIT + key, audit)
    print(
        canonical(
            {
                "id": saved,
                "orders": len(expected),
                "engines": checks,
                "benchmark": audit["benchmark"]["status"],
            }
        )
    )
    if not all(c["matched"] for c in checks.values()):
        raise SystemExit("Engine prices, sides, times or quantities differ")


def sample(download):
    from scripts import public_market_history as public

    names = ["INFY", "HDFCBANK"]
    if download:
        import httpx

        with httpx.Client(timeout=30) as client:
            for day, pins in public.PINS.items():
                for symbol in names:
                    public.equity(client, day, symbol, pins[public.SYMBOLS.index(symbol)])
    return lab.Study(
        venue="NSE",
        provider="PUBLIC_NSE_COMMUNITY",
        start="2021-02-01",
        end="2021-02-05",
        symbols=names,
        short_eligible=names,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = parser.add_subparsers(dest="task", required=True)
    index = tasks.add_parser("index")
    for key in ("venue", "symbol", "day", "provider", "sector", "index", "source"):
        index.add_argument("--" + key, required=True)
    index.add_argument("csv", type=Path)
    demo = tasks.add_parser("sample")
    demo.add_argument("--download", action="store_true")
    demo.add_argument("--python", type=Path)
    run = tasks.add_parser("run")
    run.add_argument("study", type=Path)
    verify_cmd = tasks.add_parser("verify")
    verify_cmd.add_argument("venue", choices=["NSE", "BSE"])
    verify_cmd.add_argument("key")
    verify_cmd.add_argument("--python", type=Path, required=True)
    args = parser.parse_args()
    db.initialize()
    if args.task == "index":
        print(index_file(args))
    elif args.task == "verify":
        verify(args.venue, args.key, args.python)
    else:
        spec = (
            sample(args.download)
            if args.task == "sample"
            else lab.Study.model_validate_json(args.study.read_bytes())
        )
        report = routes.run(spec)
        print(canonical(report), flush=True)
        if args.task == "sample" and args.python:
            verify(spec.venue, report["id"], args.python)


if __name__ == "__main__":
    main()
