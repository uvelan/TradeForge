"""Build, check, run and stop the single-process TradeForge terminal on loopback."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

from scripts.dependency_profiles import render
from scripts.forex_backup import DATABASES, create, restore, verify

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DIST = FRONTEND / "dist"
HOST = "127.0.0.1"
PORT = 4180


def profile():
    storage = Path(os.environ.get("TRADEFORGE_STORAGE", ROOT / "storage")).resolve()
    if (
        Path(os.environ.get("TRADEFORGE_DATA_DIR", storage / "research")).resolve()
        != storage / "research"
    ):
        raise ValueError(
            "Single-process launcher needs the standard research directory inside storage"
        )
    return storage


def install(storage, upgrade, *, without_mt5=False):
    # Never replace an interpreter or silently alter a user's global Python.
    if (
        sys.prefix == sys.base_prefix
        or sys.version_info[:2] != (3, 13)
        or sys.maxsize <= 2**32
    ):
        raise ValueError("Activate a dedicated 64-bit Python 3.13 virtual environment")
    modules = FRONTEND / "node_modules"
    if modules.is_symlink() or modules.is_junction():
        raise ValueError("Use a dedicated node_modules directory. Refusing to modify a link or junction.")
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if (
        not npm
        or subprocess.check_output(["node", "--version"], text=True)
        .strip()
        .split(".")[0]
        != "v24"
    ):
        raise ValueError("Node 24 and npm are required")
    if any((storage / p).exists() for p in DATABASES):
        if not upgrade:
            raise ValueError(
                "Use upgrade with both services stopped. It creates a verified backup first."
            )
        backup = create(storage, storage.parent / (storage.name + "-backups"))
        print("Verified pre-upgrade backup", backup, flush=True)
    with TemporaryDirectory() as tmp:
        lock = Path(tmp) / "requirements.txt"
        lock.write_text(render(ROOT, public=without_mt5), encoding="utf-8")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--require-hashes", "-r", str(lock)],
            check=True,
            cwd=ROOT,
        )
    subprocess.run([sys.executable, "-m", "pip", "check"], check=True, cwd=ROOT)
    for command in (["ci"], ["run", "build"]):
        subprocess.run([npm, *command], check=True, cwd=FRONTEND)
    check(without_mt5=without_mt5)


def check(*, without_mt5=False):
    from scripts.verify_changes import dependencies

    dependencies(["build"], without_mt5=without_mt5)
    for name in ("index.html", "catalog.html"):
        if not (DIST / name).is_file():
            raise ValueError("Build the terminal with npm run build in frontend")
    print("Locked dependencies and both frontend entry points present")


def recovery_check(backup):
    manifest = verify(backup)
    with TemporaryDirectory(prefix="tradeforge-restore-") as folder:
        destination = restore(backup, Path(folder) / "profile")
        for name in DATABASES:
            if not (destination / name).is_file():
                raise ValueError("Incomplete restored profile")
    print(
        "Verified and restored", len(manifest["files"]), "files in disposable storage"
    )


def require_separate_api_stopped():
    with socket.socket() as probe:
        if probe.connect_ex((HOST, 8000)) == 0:
            raise ValueError("Stop the separate API first")


def validate_token(token):
    if (
        not isinstance(token, str)
        or len(token) != 32
        or any(c not in "0123456789abcdef" for c in token)
    ):
        raise ValueError("Invalid terminal control record")
    return token


def listener():
    sock = socket.socket()
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, PORT))
        sock.listen()
    except BaseException:
        sock.close()
        raise
    return sock


def mount_terminal(app, directory, *, preview=False):
    """Declare offline capabilities in the document before any UI effect can run."""
    from starlette.responses import HTMLResponse
    from starlette.staticfiles import StaticFiles

    page = (directory / "index.html").read_text(encoding="utf-8")
    if page.count("<head>") != 1:
        raise ValueError("Cannot mark terminal offline. Rebuild the frontend.")
    page = page.replace("<head>", '<head><meta name="tradeforge-mt5" content="disabled">', 1)

    if preview:
        if preview not in ("public","csv","synthetic"):
            raise ValueError("Invalid preview mode")
        page = page.replace("<head>", '<head><meta name="tradeforge-preview" content="isolated">'
                            f'<meta name="tradeforge-data" content="{preview}">', 1)

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    def offline_index():
        return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                          "X-Frame-Options": "DENY"})

    app.mount("/", StaticFiles(directory=directory, html=True), name="terminal")


def serve(storage, sock, nonce):
    # Set the guard before importing either application or their workers.
    sys.modules["MetaTrader5"] = None
    os.environ["TRADEFORGE_STORAGE"] = str(storage)
    os.environ["TRADEFORGE_DATA_DIR"] = str(storage / "research")
    import uvicorn
    from tradeforge.api import app

    mount_terminal(app, DIST)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, access_log=False))
    control = storage / ".terminal-control"
    control.mkdir(parents=True, exist_ok=True)
    receipt = control / "running.json"
    stop = control / (nonce + ".stop")
    done = Event()

    def watch():
        while not done.wait(0.2):
            if stop.exists():
                server.should_exit = True
                return
            if server.started:
                break
        if not server.started or done.is_set():
            return
        tmp = control / (nonce + ".tmp")
        tmp.write_text(
            json.dumps({"pid": os.getpid(), "nonce": nonce}), encoding="utf8"
        )
        tmp.replace(receipt)
        while not done.wait(0.25):
            if stop.exists():
                server.should_exit = True
                break

    thread = Thread(target=watch, daemon=True)
    thread.start()
    try:
        server.run(sockets=[sock])
        if not server.started:
            raise RuntimeError("Local API did not start")
    finally:
        done.set()
        thread.join()
        stop.unlink(missing_ok=True)
        if receipt.exists() and json.loads(receipt.read_text())["nonce"] == nonce:
            receipt.unlink(missing_ok=True)


def background(storage):
    nonce = uuid4().hex
    flags = (
        {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.DETACHED_PROCESS
        }
        if os.name == "nt"
        else {"start_new_session": True}
    )
    control = storage / ".terminal-control"
    control.mkdir(parents=True, exist_ok=True)
    receipt = control / "running.json"
    with (control / "terminal.log").open("ab") as output:
        child = subprocess.Popen(
            [sys.executable, "-m", "scripts.terminal", "start"],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            env={
                **os.environ,
                "TF_LAUNCH_TOKEN": nonce,
                "TRADEFORGE_STORAGE": str(storage),
                "TRADEFORGE_DATA_DIR": str(storage / "research"),
            },
            **flags,
        )
    until = monotonic() + 45
    while child.poll() is None and monotonic() < until:
        if receipt.exists() and json.loads(receipt.read_text()).get("nonce") == nonce:
            print(f"TradeForge ready at http://{HOST}:{PORT} · PID {child.pid}")
            return
        sleep(0.25)
    if child.poll() is None:
        (control / (nonce + ".stop")).touch()
    raise RuntimeError(f"Launch failed. Check {control / 'terminal.log'}")


def stop(storage):
    control = storage / ".terminal-control"
    receipt = control / "running.json"
    if not receipt.is_file():
        raise ValueError("No managed terminal for this profile")
    token = validate_token(json.loads(receipt.read_text()).get("nonce"))
    (control / (token + ".stop")).touch()
    until = monotonic() + 30
    while monotonic() < until:
        if (
            not receipt.exists()
            or json.loads(receipt.read_text()).get("nonce") != token
        ):
            print("Terminal stopped")
            return
        sleep(0.25)
    raise RuntimeError("Shutdown unconfirmed. Check the terminal log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "upgrade", "check", "start", "background", "stop"):
        sub.add_parser(name)
    sub.add_parser("restore-check").add_argument("backup", type=Path)
    args = parser.parse_args()
    storage = profile()
    if args.command == "restore-check":
        return recovery_check(args.backup)
    if args.command == "stop":
        return stop(storage)
    if args.command != "check":
        require_separate_api_stopped()
    if args.command in ("install", "upgrade"):
        with listener():
            return install(storage, args.command == "upgrade")
    check()
    if args.command == "background":
        background(storage)
    elif args.command == "start":
        nonce = validate_token(os.environ.pop("TF_LAUNCH_TOKEN", uuid4().hex))
        with listener() as sock:
            serve(storage, sock, nonce)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
