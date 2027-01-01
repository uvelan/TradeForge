"""Foreground, private historical checks. No web server, lifespan, provider, scheduler or browser."""

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from scripts import t10_numerical_acceptance as chart
from scripts import verification_sources as sources

API = "/research/api/strategies/v1"


class InProcess:
    def __init__(self, loop, client):
        self.loop = loop
        self.client = client

    def get(self, path, **kwargs):
        if path not in (API + "/templates", "/api/market/candles"):
            raise ValueError("Unexpected history read")
        if path == "/api/market/candles" and kwargs["params"]["source"] != "DUKASCOPY_SAVED":
            raise ValueError("Only archived candles are permitted")
        return self.loop.run(self.client.get("/research" + path if path.startswith("/api/") else path, **kwargs))

    def post(self, path, **kwargs):
        if path not in (API, "/api/market/import/reviewed", chart.CHART_ENDPOINT):
            if not path.startswith(API + "/") or not path.endswith("/midnight-runs"):
                raise ValueError("Unexpected history action")
            if not date(2025, 12, 1) <= date.fromisoformat(kwargs["json"]["day"]) < date(2026, 12, 1):
                raise ValueError("Outside the frozen historical window")
        return self.loop.run(self.client.post("/research" + path if path.startswith("/api/") else path, **kwargs))


def charts(client, roots):
    from scripts.u01_comparison_archive import reference
    from tradeforge import pg_research

    allowed = {roots["backend"] / "research/tradeforge.sqlite3", roots["paired"] / "tradeforge.sqlite3"}

    def immutable(path):
        if path.resolve(strict=True) not in allowed:
            raise ValueError("Unapproved archive catalog")
        return sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)

    result = {}
    with patch.object(pg_research, "readonly_research", immutable):
        pairs = reference(date.fromisoformat(chart.DAY))
        for symbol in chart.SYMBOLS:
            expected, _ = chart.read_source(roots["backend"], symbol)
            actual = [
                {"time": bar["time"], **{k: Fraction(str(bar[k])) for k in chart.PRICE_FIELDS}}
                for bar in pairs[symbol]["window"]
            ]
            if actual != expected:
                raise ValueError("Paired candles differ from the reference")
            receipt = chart.verify_symbol(client, roots["backend"], symbol)
            result[symbol] = {
                k: receipt[k]
                for k in (
                    "candle_count",
                    "closed_prefixes_checked",
                    "append_invariance_checks",
                    "fixed_cutoff_future_input_checks",
                    "one_second_before_close_checks",
                )
            }
    return result


def midnight(client, root, *, diagnostic=False):
    from scripts import verify_saved_midnight as saved

    rules = json.loads((saved.ROOT / "research_backend/app/midnight_rules.json").read_bytes())
    template = next(
        row["definition"] for row in saved.checked(client.get(API + "/templates")) if row["id"] == "midnight-fvg"
    )
    result = {}
    identities = set()
    for variant in ("strict", "baseline"):
        for mode in ("approved", "control"):
            body = saved.definition_for_reference(template, variant, mode)
            definition = saved.requested_version(saved.checked(client.post(API, json=body)), variant, mode)
            identity = definition["version_id"]
            if not identity or identity in identities:
                raise ValueError("Reused version identity")
            identities.add(identity)
            proofs = [] if diagnostic else None
            report = saved.verify(client, definition, mode, saved.DOCS, rules, root, diagnose=True, proofs=proofs)
            result[variant + "-" + mode] = {
                k: report[k]
                for k in (
                    "sessions",
                    "cases",
                    "duplicate_cases",
                    "missing_cases",
                    "extra_cases",
                    "mismatched_cases",
                    "differences",
                    "projection_sha256",
                )
            }
            if diagnostic:
                result[variant + "-" + mode]["proofs"] = sorted(proofs, key=lambda row: row["sample_sha256"])
    return result


def run(root, roots, *, diagnostic=False):
    from research_backend.app import db, strategy_midnight_runs
    from scripts.verify_saved_midnight import business_counts
    from tradeforge.api import app

    if db.DATABASE.resolve() != root / "research/tradeforge.sqlite3" or db.DATABASE.exists():
        raise ValueError("Requires a new isolated scratch directory")
    with closing(sqlite3.connect(db.DATABASE)) as conn:
        conn.row_factory = sqlite3.Row
        db.initialize_sqlite(conn)
        conn.commit()

    before = business_counts(root)
    try:
        with (
            asyncio.Runner() as loop,
            patch.object(
                strategy_midnight_runs, "observe_live", side_effect=AssertionError("Live observation forbidden")
            ),
        ):
            transport = httpx.ASGITransport(app=app)
            client = httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", trust_env=False)
            try:
                counts = charts(InProcess(loop, client), roots)
                sessions = midnight(InProcess(loop, client), root, diagnostic=diagnostic)
            finally:
                loop.run(client.aclose())
    finally:
        if business_counts(root) != before or any(before.values()):
            raise RuntimeError("Business rows changed")
    return {"historical_only": True, "browser_restart_verified": False, "charts": counts, "midnight": sessions}


class IntegrityError(RuntimeError):
    pass


def recheck_sources(before, baseline):
    failures = set()
    for job in sources.SOURCES:
        try:
            sources.inspect_source(job, before[job])
        except Exception:
            failures.add(job)
        try:
            if sources.snapshot_inventory(job) != baseline[job]:
                failures.add(job)
        except Exception:
            failures.add(job)
    if failures:
        raise IntegrityError("Snapshot checks failed for " + ", ".join(sorted(failures)))


def exact(results):
    expected = {v + "-" + m for v in ("baseline", "strict") for m in ("approved", "control")}
    if set(results) != expected:
        return False
    for key, row in results.items():
        if row["sessions"] != 522 or row["cases"] != (1895 if key.startswith("strict-") else 1893):
            return False
        if any(row[k] != 0 for k in ("duplicate_cases", "missing_cases", "extra_cases", "mismatched_cases")):
            return False
    return True


def evaluate(*, archive=False, diagnostic=None):
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions")
    if diagnostic:
        from scripts import midnight_diagnostic as dual

        if archive:
            raise ValueError("Only current engines are comparable")
        identity = dual.identity(diagnostic)
    roots = {job: sources.source_root(job) for job in sources.SOURCES}
    before = sources.preflight(sources.SOURCES)
    baseline = {job: sources.snapshot_inventory(job) for job in roots}
    with TemporaryDirectory(prefix="tf-archive-") as directory:
        root = Path(directory).resolve()
        if any(root.is_relative_to(p) or p.is_relative_to(root) for p in roots.values()):
            raise ValueError("Storage overlap")
        for key in tuple(os.environ):
            if key.startswith(("TRADEFORGE_", "KITE_", "UPSTOX_", "OLLAMA_", "OPENAI_", "PG", "DATABASE_URL")):
                del os.environ[key]
        os.environ.update({sources.SOURCES[k]: str(v) for k, v in roots.items()})
        os.environ.update(
            TRADEFORGE_STORAGE=str(root),
            TRADEFORGE_DATA_DIR=str(root / "research"),
            LOCALAPPDATA=str(root / "local"),
            APPDATA=str(root / "roaming"),
        )
        sys.modules["MetaTrader5"] = sys.modules["yfinance"] = None
        try:
            if archive:
                from scripts import midnight_backtest

                with patch.object(midnight_backtest, "simulate", archive_simulator()):
                    receipt = run(root, roots)
            else:
                receipt = run(root, roots, diagnostic=bool(diagnostic))
                if diagnostic:
                    if dual.identity(diagnostic) != identity:
                        raise IntegrityError("Implementation changed during verification")
                    receipt["diagnostic"] = dict(identity, sources_sha256=dual.digest(baseline))
        finally:
            recheck_sources(before, baseline)
    return receipt


# The original receipt predates causal pending expiry. Only load the reviewed
# simulator blob in this standalone process. Never edit a response or expectation.
ARCHIVE_COMMIT = "c68ebf0b49e0edce97ee504a6fe1c556bab716d7"
ARCHIVE_SHA256 = "739d9219f457bd88359afb45f54790ee02481629d7a11efbb3250d904aa92fef"


def archive_simulator():
    path = "research_backend/app/midnight_execution.py"
    for mode in ("approved", "control"):
        receipt = Path(__file__).resolve().parents[1] / "docs/midnight-fvg/v2" / mode / "receipt.json"
        if json.loads(receipt.read_bytes())["code_sha"] != ARCHIVE_COMMIT:
            raise IntegrityError("Receipt names a different simulator revision")
    source = subprocess.run(
        ["git", "--no-replace-objects", "cat-file", "blob", f"{ARCHIVE_COMMIT}:{path}"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        check=True,
        timeout=15,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    ).stdout
    if sha256(source).hexdigest() != ARCHIVE_SHA256:
        raise IntegrityError("Original simulator identity mismatch")
    namespace = {"__name__": "research_backend.app._archive_execution", "__package__": "research_backend.app"}
    exec(compile(source, f"{ARCHIVE_COMMIT}:{path}", "exec"), namespace)
    return namespace["simulate"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    engine = parser.add_mutually_exclusive_group()
    engine.add_argument(
        "--diagnostic", choices=("main", "candidate"), help="Emit redacted evidence for a dual comparison"
    )
    engine.add_argument("--archive-engine", action="store_true", help="Replay with the exact original simulator blob")
    args = parser.parse_args()
    try:
        if args.diagnostic:
            receipt = evaluate(diagnostic=args.diagnostic)
        elif args.archive_engine:
            receipt = evaluate(archive=True)
        else:
            receipt = evaluate()
    except IntegrityError as exc:
        prior = type(exc.__context__).__name__ if exc.__context__ else "none"
        raise SystemExit(f"{exc}. Prior error {prior}") from None
    except Exception as exc:
        raise SystemExit("Private verification failed (" + type(exc).__name__ + ")") from None
    matches = exact(receipt["midnight"])
    print(
        json.dumps(
            {**receipt, "simulator": ARCHIVE_COMMIT if args.archive_engine else "current", "archive_exact": matches},
            sort_keys=True,
        )
    )
    if not matches:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
