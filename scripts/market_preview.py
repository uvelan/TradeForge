"""Build and run the isolated Connected Markets workbench on loopback."""

import argparse
import json
import os
import random
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAIRED = os.environ.get("TF_WINDOWS_PAIRED_PREVIEW") == "1"
PROFILE = Path(sys.prefix).resolve() / ("tradeforge-paired-preview" if PAIRED else "tradeforge-preview")
ORIGIN = "http://127.0.0.1:4196"
DAYS = ("2025-11-10", "2025-11-11", "2025-11-12", "2025-11-13", "2025-11-14")
BASKETS = {
    "NSE": ["SIM-ALPHA", "SIM-BETA", "SIM-GAMMA"],
    "BSE": ["SIM-DELTA", "SIM-ECHO", "SIM-FOXTROT"],
    "FX": ["EURUSD", "GBPUSD"],
}


def isolate():
    # Changes are local to this process and children. No shell state is modified.
    for name in tuple(os.environ):
        if name.upper().startswith(("TRADEFORGE_", "VITE_", "TF_LAUNCH_")):
            del os.environ[name]
    os.environ.update(TRADEFORGE_STORAGE=str(PROFILE),
                      TRADEFORGE_DATA_DIR=str(PROFILE / "research"),
                      PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    sys.modules["MetaTrader5"] = None


def revision():
    return subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True).strip()


def build_identity(head):
    from scripts.verify_changes import LOCKS

    h = sha256()
    for name in LOCKS:
        h.update((ROOT / name).read_bytes())
    return {"head":head, "locks":h.hexdigest(), "format":1}


def generate(spec, number, index):
    """Deterministic synthetic candles. No downloaded market prices or trade receipts."""
    from research_backend.app.markets import history
    rng = random.Random(f"preview-v1/{spec.venue}/{spec.symbol}/{spec.day}")
    start,end = (int(t.timestamp()) * 1000 for t in spec.bounds)
    fx = spec.venue == "FX"
    close = (109000 if fx else 40000) + number * 4500 + index * 160
    bars = []
    for minute, at in enumerate(range(start, end, 60000)):
        opening = close
        change = rng.randint(-16,16)
        if minute == 17:
            change += 150 if (index + number) % 2 else -150
        close = opening + change
        volume = rng.randint(500,1500) * (5 if minute in (17,45,120) else 1)
        bars.append([at,opening,max(opening,close)+rng.randint(1,9),
                     min(opening,close)-rng.randint(1,9),close,volume])
    return history.publish(spec,"SYNTHETIC_PREVIEW","MID" if fx else "TRADE",
                           "generated-v1",bars,end)["id"]


def trial_catalog():
    """Reuse the complete verified catalog locally. No public or private data crosses runners."""
    from contextlib import closing

    from scripts.public_catalog import connect, stats
    original = PROFILE.with_name("tradeforge-preview")
    if original.resolve() != original:
        raise ValueError("Unexpected source profile")
    with closing(connect(original)) as source, closing(connect(PROFILE, writing=True)) as target:
        source.backup(target)
        return stats(target)


def prepare(head, mode):
    from research_backend.app import db
    from research_backend.app.main import app as research
    from research_backend.app.markets import providers
    from research_backend.app.markets.contracts import Session
    from tradeforge.api import app as terminal
    # Resolve FastAPI route types before the desktop user launches the UI.
    schema = research.openapi()
    terminal.openapi()
    if any(providers.configured(v) for v in BASKETS):
        raise RuntimeError("Preview profile unexpectedly has provider access")
    db.initialize()
    records, unavailable, catalog = [], [], None
    if mode == "public":
        from scripts.public_catalog import synchronize
        from scripts.public_market_history import load_public
        records, unavailable = load_public(include_optional_hours=not PAIRED)
        catalog = trial_catalog() if PAIRED else synchronize(PROFILE)
    elif mode == "synthetic":
        for venue, symbols in BASKETS.items():
            for number, symbol in enumerate(symbols):
                for index, day in enumerate(DAYS):
                    key = generate(Session(venue=venue,symbol=symbol,day=day),number,index)
                    records.append(dict(venue=venue,symbol=symbol,day=day,id=key,source="synthetic"))
    ids = [row["id"] for row in records]
    application(mode)
    receipt = {**build_identity(head), "sessions":len(ids), "data_digest":sha256("".join(ids).encode()).hexdigest(),
               "catalog_at_build":catalog, "data_mode":mode, "sources":records, "unavailable":unavailable,
               "market_paths":sum(k.startswith("/api/markets/") for k in schema["paths"]),
               "python":sys.version.split()[0], "node":subprocess.check_output(["node","--version"],text=True).strip()}
    if mode == "public":
        receipt["cohort"] = "fixed-95" if PAIRED else "full"
    temp = PROFILE / "build.tmp"
    temp.write_text(json.dumps(receipt, indent=2),encoding="utf-8")
    temp.replace(PROFILE / "build.json")
    print(json.dumps(receipt, indent=2))


def application(mode):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    from research_backend.app.markets import routes
    from scripts.terminal import DIST, mount_terminal

    # Mount only the research desk. No MT5, provider jobs or automatic workers.
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.state.desk_preview = True
    app.include_router(routes.router,prefix="/research")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    allowed = {"history/csv","studies","portfolio","discover","screen","facts","review","cash-rules","cash-rules/replay","walk-forward","archive/compare"}

    @app.middleware("http")
    async def offline(request, call_next):
        path = request.url.path
        if request.headers.get("origin") not in (None,ORIGIN):
            return JSONResponse({"detail":"Preview is local only"},403)
        if path.startswith("/research/"):
            operation = path.removeprefix("/research/api/markets/")
            if request.method == "POST" and operation not in allowed and not (
                    operation.startswith("practice/") and len(operation)==73 and
                    all(c in "0123456789abcdef" for c in operation[9:])):
                return JSONResponse({"detail":"Unavailable in the offline preview"},403)
            if request.method not in ("POST","GET","HEAD"):
                return JSONResponse({"detail":"Unsupported preview method"},405)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; form-action 'none'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        return response

    @app.get("/research/api/markets/public-sources")
    @app.get("/preview/info")
    def info():
        return json.loads((PROFILE / "build.json").read_text(encoding="utf-8"))

    if mode == "public":
        from scripts.public_catalog import mount
        mount(app, PROFILE)
    mount_terminal(app,DIST,preview=mode)
    return app


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare","start","sync"))
    parser.add_argument("--expect", required=True, help="Exact commit for this worktree")
    parser.add_argument("--exit-on-stdin-eof", action="store_true",
                        help="Stop the disposable preview when the verifier closes its pipe")
    parser.add_argument("--data", choices=("public","synthetic","csv"), help="Preparation only. Defaults to public history")
    parser.add_argument("--group", choices=("all","equities","benchmarks","events"), default="all")
    parser.add_argument("--latest", action="store_true", help="Sync updated public history from the same repositories")
    parser.add_argument("--symbols", nargs="+", help="Sync a subset of the current stock directory")
    args=parser.parse_args()
    if args.exit_on_stdin_eof and args.mode != "start":
        parser.error("The shutdown pipe applies only to start")
    if args.mode!="sync" and (args.latest or args.symbols or args.group!="all"):
        parser.error("Download filters apply only to sync")
    if args.symbols and args.group!="equities":
        parser.error("Use --symbols with --group equities")
    if args.data and args.mode!="prepare":
        parser.error("Choose --data during prepare")
    if PAIRED and (os.environ.get("TF_WINDOWS_TRIAL") != "true" or args.mode == "sync" or args.data not in (None,"public")):
        parser.error("Fixed cohort is reserved for paired public verification")
    isolate()
    if sys.prefix==sys.base_prefix or sys.version_info[:2]!=(3,13) or sys.maxsize<=2**32:
        raise ValueError("Use a dedicated 64-bit Python 3.13 virtual environment")
    head=revision()
    if args.expect!=head:
        raise ValueError(f"Expected {args.expect}, found {head}")
    if subprocess.check_output(["git","status","--porcelain","--untracked-files=normal"],cwd=ROOT):
        raise ValueError("Use a clean worktree with a virtual environment outside it")
    if PROFILE.is_symlink() or PROFILE.resolve()!=PROFILE:
        raise ValueError("Preview directory must not be a link")
    marker=PROFILE/"preview-only"
    mode = args.data or "public"
    if not PROFILE.exists() and args.mode=="prepare":
        PROFILE.mkdir()
        marker.write_text(head+"/"+mode,encoding="ascii")
    if args.mode!="prepare" and marker.is_file():
        mode=marker.read_text(encoding="ascii").split("/")[-1]
    if mode not in ("public","synthetic","csv") or not marker.is_file() or marker.read_text(encoding="ascii")!=head+"/"+mode:
        raise ValueError("Use a dedicated new virtual environment for this revision")
    from scripts import terminal
    if args.mode=="prepare":
        if (PROFILE/"build.json").exists():
            raise ValueError("Preview already prepared. Use start or a new environment.")
        if PAIRED:
            terminal.check(without_mt5=True)
        else:
            terminal.install(PROFILE / "dependencies",False,without_mt5=True)
        prepare(head, mode)
    else:
        terminal.check(without_mt5=True)
        receipt=json.loads((PROFILE/"build.json").read_text(encoding="utf-8"))
        if PAIRED and receipt.get("cohort") != "fixed-95":
            raise ValueError("Wrong preview cohort")
        if receipt.get("data_mode")!=mode or any(receipt.get(k)!=v for k,v in build_identity(head).items()):
            raise ValueError("Preview and checkout differ")
        if args.mode=="sync":
            if mode!="public":
                raise ValueError("This operation requires a public preview")
            from scripts.public_catalog import synchronize
            synchronize(PROFILE, args.group, args.latest, [s.upper() for s in args.symbols or []])
            return
        import uvicorn
        print(f"Offline preview at {ORIGIN} · {mode} history",flush=True)
        if not args.exit_on_stdin_eof:
            uvicorn.run(application(mode),host="127.0.0.1",port=4196,access_log=False)
            return
        from threading import Thread
        server = uvicorn.Server(uvicorn.Config(application(mode), host="127.0.0.1",
                                                port=4196, access_log=False))

        def watch_parent():
            try:
                while os.read(sys.stdin.fileno(), 1024):
                    pass
            finally:
                server.should_exit = True

        Thread(target=watch_parent, daemon=True).start()
        server.run()
        if not server.started:
            raise RuntimeError("The public preview did not start")


if __name__ == "__main__":
    try:
        main()
    except (ValueError,OSError,RuntimeError,subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
