"""Private local readiness report. No service startup, network provider or account probes."""
import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

from scripts.baseline_receipts import receipt
from scripts.postgres_migrate import digest_rows
from scripts.t04_cutover_rehearsal import DATABASES, readonly
from tradeforge import postgres
from tradeforge.pg_snapshot import metadata as store_metadata, projection

ROOT = Path(__file__).resolve().parents[1]


def compare_postgres(database, stores):
    """Match a disposable PostgreSQL restore to current portable receipts, not migration-era counts."""
    if not re.fullmatch("restore_[0-9a-f]{12}", database):
        raise ValueError("Only a disposable restore database is allowed")
    counts = {}
    with postgres.open_pg("research", "reader", database=database) as pg, pg.transaction():
        pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if pg.execute("SELECT current_database(), current_user").fetchone() != (database, "tf_reader"):
            raise ValueError("Unexpected restore connection")
        for schema in ("catalog", "research"):
            spec, _ = store_metadata(pg, schema)
            saved = stores[schema]
            actual = {row[0] for row in pg.execute(
                "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname=%s", (schema,))}
            if set(spec["tables"]) != set(saved["counts"]) or actual != set(saved["counts"]):
                raise ValueError("Inconsistent table set")
            for name, table in spec["tables"].items():
                if "AUTOINCREMENT" in table["ddl"].upper():
                    sequence = pg.execute("SELECT pg_get_serial_sequence(%s,%s)",
                                          (schema + "." + name, table["alias"])).fetchone()[0]
                    last = pg.execute(f"SELECT last_value - (NOT is_called)::int FROM {sequence}").fetchone()[0]
                    if saved["sequences"].get(name, 0) != last:
                        raise ValueError("Portable sequence differs from PostgreSQL")
                _, columns, order = projection(table)
                with pg.cursor(name="receipt") as rows:
                    rows.execute(f"SELECT {columns} FROM {schema}.{name} ORDER BY {order}")
                    if digest_rows(rows) != [saved["counts"][name], saved["hashes"][name]]:
                        raise ValueError("PostgreSQL and portable data differ")
            counts[schema] = len(spec["tables"])
    return counts


def _command(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, stderr=subprocess.DEVNULL, timeout=20)


def _version(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _tasks():
    if os.name != "nt":
        return None
    try:
        result = _command("powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                          "Get-ScheduledTask -TaskName 'TradeForge*' -ErrorAction Stop | "
                          "ForEach-Object { $_.State.ToString() }")
    except (subprocess.SubprocessError, OSError):
        return None
    return sorted(result.decode("ascii").split())


def readiness(workspace):
    workspace = workspace.resolve(strict=True)
    state = _command("git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all", cwd=workspace)
    if Path(_command("git", "rev-parse", "--show-toplevel", cwd=workspace).decode().strip()).resolve() != workspace:
        raise ValueError("Specify the repository root")
    head = _command("git", "rev-parse", "HEAD", cwd=workspace).decode().strip()
    versions = {n: _version(n) for n in ("pytest", "fastapi", "pyarrow", "psycopg", "MetaTrader5")}
    storage = Path(os.getenv("TRADEFORGE_STORAGE", workspace / "storage")).resolve()
    data = Path(os.getenv("TRADEFORGE_DATA_DIR", storage / "research")).resolve()
    bindings = {"catalog": postgres.active(storage / DATABASES[0], "catalog"),
                "research": postgres.active(data / "tradeforge.sqlite3", "research")}
    names = ("KITE_API_KEY", "KITE_ACCESS_TOKEN", "UPSTOX_ACCESS_TOKEN", "OANDA_PRACTICE_TOKEN",
             "OLLAMA_MODEL", "MONITOR_STUDY", "FORWARD_STUDY", "CONTINUATION_STUDY", "REGIME_STUDY",
             "MIDNIGHT_QUOTES", "MIDNIGHT_CALENDARS", "MIDNIGHT_STRATEGY_MANIFEST", "STORAGE", "DATA_DIR")
    report = dict(head=head, dirty=bool(state), status_sha256=hashlib.sha256(state).hexdigest(),
                  os=platform.system(), cpus=os.cpu_count(), workspace_free_bytes=shutil.disk_usage(workspace).free,
                  python=platform.python_version(), packages=versions, tradeforge_task_states=_tasks(),
                  node=_command("node", "--version").decode().strip() if shutil.which("node") else None,
                  postgres_binding=bindings, supported_schema=postgres.VERSION, standard_layout=data == storage / "research",
                  environment_presence={n: bool(os.getenv("TRADEFORGE_" + n)) for n in names})
    return report


def inspect_restore(restored, database):
    portable = receipt(restored)
    report = {}
    report["portable"] = {s: len(info["counts"]) for s, info in portable["stores"].items()}
    with readonly(restored.resolve() / DATABASES[1], immutable=True) as conn:
        report["minute_coverage"] = conn.execute(
            "SELECT venue, COUNT(DISTINCT symbol), MIN(day), MAX(day) FROM market_hours GROUP BY venue ORDER BY venue"
        ).fetchall()
        report["daily_coverage"] = conn.execute(
            """SELECT venue, COUNT(DISTINCT symbol), MIN(json_extract(payload,'$.data.bars[0].date')),
            MAX(json_extract(payload,'$.data.bars[#-1].date')) FROM daily_research
            WHERE kind='HISTORY' GROUP BY venue ORDER BY venue"""
        ).fetchall()
    if database:
        report["postgres_matched_tables"] = compare_postgres(database, portable["stores"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--postgres-restore")
    args = parser.parse_args()
    if args.postgres_restore and not args.restored:
        parser.error("PostgreSQL comparison requires --restored")
    try:
        report = readiness(args.workspace)
        if args.restored:
            report.update(inspect_restore(args.restored, args.postgres_restore))
    except Exception as exc:
        parser.exit(1, f"Readiness check failed ({type(exc).__name__}). Check source, restore and permissions.\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
