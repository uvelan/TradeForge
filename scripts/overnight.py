"""User-started V3 paper supervision, observation renewal and offline reports."""
import argparse
from datetime import UTC, date, datetime
from pathlib import Path
import json
import sqlite3
import subprocess
from contextlib import closing
import sys
from uuid import uuid4

from research_backend.app import db, paper_desk as desk, paper_runtime as runtime
from research_backend.app.markets import instrument_registry as registry, providers, stream_store
from scripts import ai_comparison as cmp, overnight_runtime, overnight_supervisor
from scripts.ai_history import LOCAL


def _today():
    return datetime.fromtimestamp(providers.now()/1000, UTC).date()


def _matches(items, group):
    keys = ("identity", "mapping_version", "symbol", "scale")
    return (len(items) == len(group["members"]) == 4
            and group["provider"] == "MT5" and group["venue"] == "FX"
            and {r["symbol"] for r in items} == set(LOCAL)
            and all(r["provider"] == "MT5" and r["venue"] == "FX" for r in items)
            and {tuple(r[k] for k in keys) for r in items}
            == {tuple(r[k] for k in keys) for r in group["members"]})


def _snapshot(conn, day):
    ctrl = desk.settings(conn)
    plan = desk.available(conn)
    if not plan or set(ctrl["pools"]) != {desk.FX}:
        raise ValueError("Active FX paper profile required")
    book, cfg = runtime._book(conn, desk.FX, ctrl)
    if book.state.get("mode") != "PAPER":
        raise ValueError("Paper account required")
    group, = plan["groups"]
    old = registry.read(conn, cfg.registry_id)
    items = old["instruments"]
    key = registry.current_id(conn, day)
    current = registry.read(conn, key) if key else None
    eligible = (registry.current_id(conn, old["day"]) == cfg.registry_id
                and ctrl["profile"] == plan["profile"] and ctrl["plan"] == plan["revision"]
                and set(ctrl["pools"][desk.FX]) == {i["identity"] for i in items}
                and old["order_authority"] is False and old["day"] <= day and _matches(items, group))
    if current:
        eligible = (eligible and current["order_authority"] is False and _matches(current["instruments"],group)
                    and all(not i["reasons"] for i in current["instruments"]))
    else:
        changed = conn.execute("SELECT 1 FROM desk_report WHERE kind>? AND kind<? LIMIT 1",
                               (registry.KIND+"/"+old["day"],registry.KIND+"/"+day)).fetchone()
        eligible = eligible and not changed
    ready = False
    if eligible and key == cfg.registry_id and ctrl["state"] == "RUNNING":
        state = stream_store._load(conn, group["stream_id"])
        ready = bool(state and stream_store._active(state, providers.now()))
    return dict(state=ctrl["state"], order_authority=False, mode="PAPER", eligible=eligible,
                ready=ready, registered=bool(key), flat=desk.flat(book.state),
                profile=ctrl["profile"], revision=ctrl["revision"], previous=ctrl.get("previous"), plan=ctrl["plan"],
                source=cfg.registry_id, cutoff_before_ms=cfg.cutoff_before_ms), items


def _demo():
    import MetaTrader5 as mt
    from scripts.ai_live_paper import check_terminal
    if not mt.initialize(timeout=5000):
        return False
    try:
        check_terminal(mt)
        return mt.account_info().trade_mode == mt.ACCOUNT_TRADE_MODE_DEMO
    except Exception:
        return False
    finally:
        mt.shutdown()


def inspect_desk(*, demo=None):
    today = _today()
    folder = cmp.OVERNIGHT/str(today)
    oldest = cmp._session_folder(folder)
    path = oldest/"book.json"
    prior = cmp._checkpoint(path) if path.exists() else None
    orphan = oldest.name if prior and cmp._exposed(prior) else None
    try:
        with db.transaction() as conn:
            conn.execute("BEGIN")
            state, _ = _snapshot(conn, str(today))
        probe = state["eligible"] and state["state"] == "RUNNING" and today.weekday() < 5
        verified = (probe and _demo()) if demo is None else demo
    except Exception:
        # _session_folder has already scanned all dated checkpoints. A
        # persistent stop must still complete after draining an offline desk.
        if (not orphan and not (cmp.OVERNIGHT / "stop").exists()) or (prior and prior["version"] != 3):
            raise
        # The validated diagnostic checkpoint still needs a protective worker.
        # Never pin controls or permit admissions from this fallback.
        return dict(state="OFF", order_authority=False, mode="PAPER", eligible=False,
                    ready=False, registered=False, flat=False, demo=False, stopped=False,
                    profile="unavailable", revision="unavailable", plan="unavailable", oldest=orphan)
    return dict(state, demo=verified, oldest=orphan, stopped=bool(prior and prior["status"] == "STOPPED"))


def renew(expected, day):
    today = _today()
    if (day != str(today) or today.weekday() >= 5 or expected["demo"] is not True
            or expected.get("oldest") or overnight_supervisor.entry_closed(providers.now(), expected)
            or not _demo()):
        return False
    with db.transaction() as conn:
        conn.execute("BEGIN")
        _, items = _snapshot(conn, day)
    declarations = [{k: item[k] for k in registry.Declaration.model_fields} for item in items]

    def guard(conn, current, entries):
        actual, _ = _snapshot(conn, day)
        base = cmp.OVERNIGHT
        folder = base/day
        if (cmp._session_folder(folder) != folder or (folder/"book.json").exists()
                or current or today != _today() or overnight_supervisor.entry_closed(providers.now(), actual)
                or actual["state"] != "RUNNING" or not actual["flat"]
                or not actual["eligible"] or any(actual[k] != expected.get(k) for k in actual)
                or (base/"stop").exists() or (base/day/"stop").exists()
                or any(e["reasons"] for e in entries)
                or not _matches(entries, desk.available(conn)["groups"][0])):
            raise ValueError("Renewal requires an unchanged flat demo desk")

    base = cmp.OVERNIGHT
    base.mkdir(parents=True, exist_ok=True)
    # Acquire the writer's lock first so no comparison exposure can race renewal.
    with closing(sqlite3.connect(base/"worker.sqlite3", timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        if not _demo():
            return False
        registry._register(registry.Registration(day=day, instruments=declarations), guard=guard)
    return True


def pnl(folder):
    """Read a reconciled checkpoint and verified recorder quotes without submitting any actions."""
    from scripts.overnight_pnl import marked_row
    from research_backend.app.markets import paper_quotes
    from research_backend.app.paper_budget import Blocked

    session = overnight_runtime.reconcile(cmp._checkpoint(folder/"book.json"))
    books = session["books"]
    identities = {pos["item"]["identity"] for book in books.values()
                  for pos in book["state"]["positions"].values()}
    views = {}
    with db.transaction() as conn:
        conn.execute("BEGIN")
        at = providers.now()
        for key in sorted(identities):
            try:
                views[key] = paper_quotes.read(conn, session["config"]["revision"], key, at)
            except Blocked:
                continue
    now = providers.now()
    if not 0 <= now-session["updated_ms"] <= 30_000 and session["status"] != "STOPPED":
        views = {}
        status = "STALE"
    else:
        status = session["status"]
    model = session["research"]["model"]
    return dict(status=status, day=folder.name, order_authority=False, diagnostic_only=True,
                updated_ms=session["updated_ms"], as_of_ms=now, ready=session["ready"],
                setups=len(session["reviews"]), model=model["status"], training_rows=model["count"],
                rows=[marked_row(arm, book, views, now) for arm, book in books.items()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("watch", "stop", "report", "export", "status", "pnl"))
    parser.add_argument("--renew", action="store_true", help="Opt in to matching weekday demo registries")
    parser.add_argument("--day", type=date.fromisoformat)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    base = cmp.OVERNIGHT
    folder = base/str(args.day or _today())
    if args.day and args.action not in ("report", "export"):
        parser.error("--day only selects a report or export")
    if args.out and args.action != "export":
        parser.error("--out is valid only with export")
    if args.renew and args.action != "watch":
        parser.error("--renew is valid only with watch")
    if args.action == "stop":
        base.mkdir(exist_ok=True, parents=True)
        (base/"stop").touch()
    elif args.action == "watch":
        def spawn():
            token = uuid4().hex
            proc = subprocess.Popen([sys.executable, "-B", "-m", "scripts.ai_comparison",
                                     "--overnight", "--writer-token", token],
                                    cwd=Path(__file__).resolve().parents[1])
            proc.writer_token = token
            return proc

        print(overnight_supervisor.run(base, inspect_desk, renew, spawn,
                                       lambda day: overnight_runtime.publish(base/day),
                                       allow_renewal=args.renew, continuous=True))
    elif args.action == "pnl":
        print(json.dumps(pnl(cmp._session_folder(folder)), indent=2))
    elif args.action == "report":
        print(json.dumps(overnight_runtime.publish(folder), indent=2))
    elif args.action == "export":
        from scripts.overnight_exports import export
        if not args.out:
            parser.error("Choose a new directory with --out")
        session = overnight_runtime.reconcile(cmp._checkpoint(folder/"book.json"))
        print(json.dumps(export(session, args.out), indent=2))
    else:
        from research_backend.app.agent_live_ai import project_comparison
        if (base/"supervisor.json").exists():
            state = json.loads((base/"supervisor.json").read_bytes())
            now = providers.now()
            state["supervisor_age_ms"] = now - state["last_heartbeat"]
            if state.get("worker_ms") is not None:
                state["worker_age_ms"] = now - state["worker_ms"]
            if not 0 <= state["supervisor_age_ms"] <= overnight_supervisor.STALE_MS:
                state["phase"] = "stale_supervisor"
            print(json.dumps(state))
        if (base/"status.json").exists():
            # Recheck heartbeat and quote freshness even if the writer has stopped.
            raw = json.loads((base/"status.json").read_bytes())
            panel = project_comparison(raw, providers.now(), overnight=True)
            if panel is None:
                raise ValueError("Invalid overnight status")
            print(json.dumps(panel))


if __name__ == "__main__":
    main()
