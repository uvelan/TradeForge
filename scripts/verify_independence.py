"""Verify the frozen legacy surface offline. Never enter a FastAPI lifespan."""

import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "docs" / "independence"
# Pin the whole reviewed manifest, including the full set of artefacts and safety fields.
BASELINE_SHA256 = "b5de2eb67d8872c88b9ce43796353f74adb02f8b20b3af185d281f80a25a4ce6"
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def snapshot(surfaces):
    operations = {}
    declarations = {}
    for name, prefix, spec in surfaces:
        if name in declarations:
            raise ValueError("Duplicate API surface")
        declarations[name] = digest({k: v for k, v in spec.items() if k != "paths"})
        for path, item in spec["paths"].items():
            inherited = {k: v for k, v in item.items() if k not in METHODS}
            for method, op in item.items():
                if method not in METHODS:
                    continue
                key = f"{name} {method.upper()} {prefix}{path}"
                if key in operations:
                    raise ValueError(f"Duplicate operation {key}")
                operations[key] = [op["operationId"], digest([inherited, op])]
    return {"declarations": declarations, "operations": operations}


def current():
    from research_backend.app import job_ownership
    from research_backend.app.main import app as research
    from tradeforge.api import app
    from tradeforge.observation import ObservationOnly

    for api, kwargs in [(app, {}), (research, {"research": True})]:
        registrations = [(m.args, m.kwargs) for m in api.user_middleware if m.cls is ObservationOnly]
        if registrations != [((), kwargs)]:
            raise ValueError("Managed observation middleware changed")
    if [getattr(r, "app", None) for r in app.routes if getattr(r, "path", "") == "/research"] != [research]:
        raise ValueError("Research mount changed")
    result = snapshot([("root", "", app.openapi()), ("/research", "/research", research.openapi())])
    result["jobs"] = sorted(" ".join(key) for key in job_ownership.JOBS)
    return result


def differences(expected, actual):
    changes = []
    for section in ("operations", "declarations"):
        old, new = expected[section], actual[section]
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                changes.append(f"{section}: {key}")
    if actual["jobs"] != expected["jobs"]:
        changes.append("schedule identities")
    return changes


def verify_registers(folder=REFERENCE):
    frozen = (folder / "baseline.json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(frozen).hexdigest() != BASELINE_SHA256:
        raise ValueError("Unreviewed baseline manifest")
    baseline = json.loads(frozen)
    for name, receipt in baseline["artifacts"].items():
        path = folder / name
        if path.is_symlink() or path.resolve().parent != folder.resolve():
            raise ValueError("Reference must be a local file")
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != receipt:
            raise ValueError(f"Unreviewed reference change: {name}")
    with (folder / "operations.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    reference = json.loads((folder / "api.json").read_text(encoding="utf-8"))
    keys = {r["Operation"]: r["ID"] for r in rows}
    if len(rows) != 524 or len(keys) != len(rows) or keys != {k: v[0] for k, v in reference["operations"].items()}:
        raise ValueError("API register and snapshot disagree")
    if Counter(r["Operation"].split()[1] for r in rows) != {"GET": 282, "POST": 242}:
        raise ValueError("API method counts changed")
    if any(not r["Steward"] or not r["Handler"] or not r["Reviewer"] for r in rows):
        raise ValueError("Unassigned operation")
    return reference


@contextmanager
def isolated_cli():
    with TemporaryDirectory(prefix="tf-reference-") as folder:
        # Only this short-lived CLI process is modified. No inherited provider or data settings.
        for key in tuple(os.environ):
            if key.startswith(
                ("TRADEFORGE_", "KITE_", "UPSTOX_", "OLLAMA_", "OPENAI_", "PG", "DATABASE_URL", "OANDA_", "FMP_")
            ):
                del os.environ[key]
        os.environ.update(
            TRADEFORGE_STORAGE=folder,
            TRADEFORGE_DATA_DIR=str(Path(folder) / "research"),
            LOCALAPPDATA=str(Path(folder) / "local"),
            APPDATA=str(Path(folder) / "roaming"),
        )
        sys.modules["MetaTrader5"] = None
        sys.modules["yfinance"] = None
        yield verify_registers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with isolated_cli() as reference:
        errors = differences(reference, current())
        if errors:
            raise SystemExit("Legacy contract drift\n" + "\n".join(errors))
        print("Legacy declarations match: 524 operations, 8 schedule keys. Runtime parity untested.")


if __name__ == "__main__":
    main()
