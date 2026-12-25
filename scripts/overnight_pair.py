"""Shadow today's overnight paper books using the same recorded quotes and review IDs."""
from contextlib import closing
from pathlib import Path
import argparse
import hashlib
import json
import sqlite3
import time

from research_backend.app.markets.contracts import digest
from scripts import ai_comparison as cmp, overnight, overnight_runtime, overnight_trained
from scripts.ai_history import save
from scripts.overnight_pnl import marked_row

ROOT = cmp.OVERNIGHT.parent / "fx-candidate"
ACTIVE = ("MONITORING", "WAITING_FOR_QUOTES")


def pin(path, expected, run, now):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Unverified candidate settings")
    cfg = json.loads(raw)
    model, weights = cfg["model"], cfg["weights"]
    if (cfg["order_authority"] is not False or cfg["diagnostic_only"] is not True
            or cfg["forex_run"] != run or model["status"] != "FITTED" or model["cutoff_ms"] >= now
            or cfg["calibration_last"] >= str(overnight._today()) or not 0 < model["study_threshold"] < 1
            or set(cfg["cutoffs"]) != set("BCDI") or not all(-1 < x < 1 for x in cfg["cutoffs"].values())
            or len(cfg["k_min_moves"]) != 2 or not all(type(x) is int and x >= 0 for x in cfg["k_min_moves"])
            or overnight_trained.rules._chk_weights(weights)):
        raise ValueError("Invalid research policy")
    candidate = dict(cutoffs=cfg["cutoffs"], k_min_moves=cfg["k_min_moves"], sha256=expected)
    return dict(model=model, weights=weights, candidate=candidate, pin=digest([model, weights, candidate]))


def mirror(s, control):
    """Copy decisions available now, never the control votes of H or the derived strategies."""
    for key, src in control["reviews"].items():
        if src["facts"]["close_ms"] < s["started_ms"]:
            continue
        dest = s["reviews"].setdefault(key, {})
        for name in ("facts", "formation", "at", "seq", "ml", "gemma", "bonsai", "context"):
            if name in src:
                if name in dest and dest[name] != src[name]:
                    raise ValueError("Control changed an archived review")
                dest[name] = src[name]
        if "quant" not in dest:
            dest["quant"] = overnight_trained.quant(s["research"], dest)


def decision_counts(session, arm, through):
    """Count timely filter passes separately from actual reservations and fills."""
    book = session["books"][arm]
    yes = 0
    for raw in session["reviews"].values():
        if raw["at"] > through:
            continue
        row = overnight_trained.inputs(arm, raw, session["research"])
        if all((vote := row.get(name)) and vote["verdict"] == "PASS" and "error" not in vote
               and raw["at"] <= vote["finished_ms"] <= through
               and vote["finished_ms"] < row["facts"]["close_ms"] + 60000 for name in cmp.ALL_ARMS[arm]):
            yes += 1
    results = [r["result"]["status"] for r in book["actions"] if r["at"] <= through]
    reasons = [ev.get("reason") for ev in book["events"] if ev["at"] <= through]
    return dict(passed=yes, reserved=results.count("RESERVED"), cancelled=results.count("CANCELLED"),
                no_retest=reasons.count("NO_RETEST"), invalidated=reasons.count("FVG_INVALIDATED"),
                stale=reasons.count("STALE"))


def side(s, views, now):
    rows = []
    for arm, book in s["books"].items():
        mark = marked_row(arm, book, views, now)
        closed = book["state"]["episodes"]
        sides = {r["result"]["reservation"]: r["data"]["side"] for r in book["actions"]
                 if r["result"]["status"] == "RESERVED"}
        trades = [dict(symbol=book["slots"][e["identity"]]["definition"]["symbol"],
                       side=sides[e["reservation"]], opened_ms=e["opened_ms"],
                       closed_ms=e["closed_ms"], cents=e["native_net"], mark_ms=None) for e in closed]
        for p in mark["positions"]:
            trades.append(dict(symbol=p["symbol"], side=p["side"], opened_ms=p["opened_ms"],
                               closed_ms=None, cents=p["floating_cents"], mark_ms=p["mark_ms"]))
        rows.append(dict(arm=arm, pending=mark["pending"], trades=trades, priced=mark["floating_cents"] is not None,
                         counts=decision_counts(s, arm, s["updated_ms"])))
    return dict(started_ms=s["started_ms"], updated_ms=s["updated_ms"], status=s["status"],
                ready=s["ready"], setups=len(s["reviews"]), rows=rows)


def snapshot(control, s, views):
    at = s["updated_ms"]
    return dict(updated_ms=at, diagnostic_only=True, order_authority=False,
                current=side(control, views, at), trained=side(s, views, at))


def source(path, run=None):
    s = cmp._checkpoint(path)
    if s["version"] != 3 or "candidate" in s["research"] or (run and s["run"] != run):
        raise ValueError("Wrong control")
    return overnight_runtime.reconcile(s)


def watch(folder, policy, sha):
    ctrl = cmp.OVERNIGHT / folder.name / "book.json"
    path = folder / "book.json"
    prior = cmp._checkpoint(path) if path.exists() else None
    try:
        control = source(ctrl)
        run = control["run"]
        frozen = pin(policy, sha, run, cmp.providers.now())
        state = overnight.inspect_desk()
        if (not state["demo"] or not state["ready"] or state["mode"] != "PAPER"
                or state["order_authority"] is not False or control["status"] not in ACTIVE
                or not 0 <= cmp.providers.now()-control["updated_ms"] <= 10000
                or any((d/"stop").exists() for d in (ROOT, folder, ctrl.parent, cmp.OVERNIGHT))):
            raise ValueError("Need a fresh running demo paper desk")
        if prior and (prior["research"] != frozen or prior["run"] != run
                      or prior["control_started_ms"] != control["started_ms"] or prior["config"] != control["config"]):
            raise ValueError("Session pin mismatch")
    except Exception as exc:
        if not prior or not cmp._exposed(prior):
            raise
        # The archived paper ledger is still authoritative for exits. Do not
        # resume admissions on a different run or an unverified demo profile.
        print("Protecting existing paper positions only", type(exc).__name__, flush=True)
        s, config = cmp.start(cmp.providers.now(), None, path, overnight=True)
        while cmp._exposed(s):
            stop = any((d/"stop").exists() for d in (ROOT, folder, ctrl.parent, cmp.OVERNIGHT))
            cmp.tick(s, config, stop, protect_only=True)
            save(path, s)
            if cmp._exposed(s):
                time.sleep(1)
        return
    s, config = cmp.start(cmp.providers.now(), run, path, overnight=True)
    if not prior:
        if s["config"] != control["config"]:
            raise ValueError("Paper settings differ")
        s.update(research=frozen, control_started_ms=control["started_ms"])
    print("Paper comparison", folder.name, sha, flush=True)
    while True:
        stop = any((d/"stop").exists() for d in (ROOT, folder, ctrl.parent, cmp.OVERNIGHT))
        try:
            control = source(ctrl, run)
            fresh = (control["status"] in ACTIVE and 0 <= cmp.providers.now()-control["updated_ms"] <= 10000
                     and control["started_ms"] == s["control_started_ms"] and s["config"] == control["config"])
            stop |= control["status"] in ("DRAINING", "STOPPED")
            if fresh and not stop and s["status"] != "DRAINING":
                mirror(s, control)
        except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, cmp.Blocked) as exc:
            print("Control unavailable", type(exc).__name__, flush=True)
            fresh = False
        views = cmp.tick(s, config, stop, protect_only=not fresh)
        s["review_pin"] = digest(s["reviews"])
        save(path, s)
        try:
            save(ROOT/"paired.json", snapshot(control, s, views))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print("Display unavailable", type(exc).__name__, flush=True)
        if s["status"] == "STOPPED":
            overnight_runtime.reconcile(s)
            return
        time.sleep(1)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("policy", type=Path)
    args.add_argument("sha256")
    opts = args.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ROOT/"worker.sqlite3", timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        folder = cmp._session_folder(ROOT / str(overnight._today()))
        folder.mkdir(exist_ok=True)
        if folder.name != str(overnight._today()):
            (folder/"stop").touch()
        for attempt in range(5):
            try:
                return watch(folder, opts.policy, opts.sha256)
            except Exception:
                import traceback
                traceback.print_exc()
                if attempt == 4:
                    raise
                time.sleep(3)


if __name__ == "__main__":
    main()
