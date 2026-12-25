"""Run both saved Midnight Chromium journeys on disposable historical and fixture servers."""
import argparse
import json
from contextlib import contextmanager
from pathlib import Path
import os
import subprocess
import tempfile
import time

import httpx

from scripts.midnight_strategy_fixture import write_fixture
from scripts.verify_midnight_operator import free_port, server
from scripts.verify_saved_midnight_plan import fixture_manifest

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


@contextmanager
def frontend_preview(api_port, storage):
    ui_port = free_port()
    url = f"http://127.0.0.1:{ui_port}"
    env = dict(os.environ, TRADEFORGE_E2E_API_PORT=str(api_port), TRADEFORGE_E2E_UI_PORT=str(ui_port))
    log_path = storage / "vite.log"
    (storage / "ports.json").write_text(json.dumps({"api": api_port, "ui": ui_port}))
    with log_path.open("w") as log:
        proc = subprocess.Popen(
            ["node", "node_modules/vite/bin/vite.js", "--config", "e2e/vite.config.ts",
             "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
            cwd=FRONTEND, env=env, stdout=log, stderr=log,
        )
        try:
            with httpx.Client(trust_env=False, timeout=2) as client:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError(log_path.read_text(errors="replace")[-2000:])
                    try:
                        if client.get(url + "/api/health").is_success:
                            break
                    except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError, httpx.TimeoutException) as exc:
                        # Only the startup probe can wait for a resetting loopback proxy.
                        # A failed browser assertion is never retried.
                        with (storage / "startup.log").open("a") as trace:
                            print(type(exc).__name__, str(exc), file=trace)
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Vite preview did not reach the isolated API")
            yield url
        finally:
            if proc.poll() is None:
                proc.terminate()
            (storage / "vite-exit.txt").write_text(str(proc.wait(timeout=20)))


def verify(data, out, fixtures_only=False, *, historical_only=False):
    if not fixtures_only and (data is None or not data.is_dir()):
        raise ValueError(f"Historical quote directory is missing: {data}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Use a fresh browser evidence directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tradeforge-saved-midnight-") as tmp:
        root = Path(tmp)
        phases = ("fixture", "reopen", "unrecognized")
        projects=("historical","relocated") if historical_only else phases if fixtures_only else ("historical","relocated",*phases)
        for project in projects:
            logs = out / "servers" / project
            logs.mkdir(parents=True)
            # Relaunch the API and browser against the fixture's persisted database for the reopen phase.
            storage = root / {"reopen": "fixture", "relocated": "historical"}.get(project, project)
            storage.mkdir(exist_ok=True)
            if project in ("historical", "relocated"):
                quotes = data
                manifest = None
                if project == "relocated":
                    manifest = storage / "archive-copy.json"
                    manifest.write_bytes((ROOT / "docs/midnight-fvg/manifest.json").read_bytes())
                url_key = "MIDNIGHT_BROWSER_URL"
            else:
                quotes = storage / "mt5-archive"
                manifest = quotes / "manifest.json" if project == "reopen" else write_fixture(quotes)
                if project == "unrecognized":
                    changed = json.loads(manifest.read_bytes())
                    changed["note"] = "Unregistered manifest over the same synthetic candles"
                    manifest.write_text(json.dumps(changed), encoding="utf-8")
                url_key = "MIDNIGHT_FIXTURE_BROWSER_URL"
            with fixture_manifest(manifest), server(ROOT, quotes, storage, logs=logs) as api:
                with frontend_preview(api.base_url.port, logs) as url:
                    child=dict(os.environ, **{url_key:url}, MIDNIGHT_EVIDENCE_DIR=str(out))
                    reporter="line"
                    if folder:=child.get("TRADEFORGE_PRIVATE_EVIDENCE"):
                        reporter="line,junit"
                        child["PLAYWRIGHT_JUNIT_OUTPUT_FILE"]=str(Path(folder)/(project+".xml"))
                    subprocess.run(
                        ["node", "node_modules/@playwright/test/cli.js", "test",
                         "--config", "playwright.saved-midnight.config.ts", "--project", project,
                         "--retries=0", "--reporter="+reporter, "--output", str(out / "playwright" / project)],
                        cwd=FRONTEND, check=True,
                        env=child,
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--data", type=Path, help="Original MetaQuotes-Demo quote directory")
    source.add_argument("--fixtures-only", action="store_true", help="Controlled browser phases only")
    parser.add_argument("--out", required=True, type=Path, help="Fresh directory for screenshots and API readbacks")
    parser.add_argument("--historical-only",action="store_true",help="Run only original archive phases")
    args = parser.parse_args()
    if args.historical_only and not args.data:
        parser.error("--historical-only requires original --data")
    verify(args.data.resolve() if args.data else None, args.out.resolve(), args.fixtures_only,historical_only=args.historical_only)
