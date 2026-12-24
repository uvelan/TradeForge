# scripts/overnight_report.py
from collections import Counter
from datetime import datetime, timezone
import re

ARMS = tuple("ABCDEFGHIJKL")
MODELS = ("ml", "gemma", "bonsai", "quant")
MODEL_ARMS = {"ml": "B", "gemma": "E", "bonsai": "F", "quant": "H"}
STATUSES = frozenset({"MONITORING", "WAITING_FOR_QUOTES", "STOPPED", "DRAINING", "PAUSED", "STARTING"})
VERDICTS = frozenset({"SKIP", "PASS"})
_EXP = ("expir", "timeout", "timed_out", "stale")
_UNA = ("unavail", "error", "exception", "offline", "unreachable", "rate_limit", "connection")
_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

def _dict(v, name):
    if not isinstance(v, dict):
        raise ValueError(f"{name} must be dict")
    return v

def _list(v, name):
    if not isinstance(v, list):
        raise ValueError(f"{name} must be list")
    return v

def _int(v, name, mn=None):
    if type(v) is not int or (mn is not None and v < mn):
        raise ValueError(f"{name} invalid int")
    return v

def _str(v, name):
    if type(v) is not str:
        raise ValueError(f"{name} must be str")
    return v

def _utc(ms):
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError("timestamp out of range") from exc

def _code(reason):
    s = (reason or "").strip()
    return "unspecified" if not s else (s if _CODE.match(s) else "unclassified")

def build_report(session):
    s = _dict(session, "session")
    if type(s.get("version")) is not int or s["version"] != 3:
        raise ValueError("version must be 3")
    if s.get("diagnostic_only") is not True or s.get("order_authority") is not False:
        raise ValueError("diagnostic_only=True and order_authority=False required")
    if "reconciled" in s and type(s["reconciled"]) is not bool:
        raise ValueError("reconciled must be bool")
    status = _str(s.get("status"), "status")
    if status not in STATUSES:
        raise ValueError("invalid status")
    started = _int(s.get("started_ms"), "started_ms", 0)
    updated = _int(s.get("updated_ms"), "updated_ms", 0)
    end = _int(s.get("end_ms"), "end_ms", 0)
    if updated < started or end < started:
        raise ValueError("invalid session timestamps")
    books = _dict(s.get("books"), "books")
    if set(books) != set(ARMS):
        raise ValueError("books must contain exact arms A-L")
    rows, rej = [], Counter()
    ev_c = {"blocked": 0, "rejected": 0, "other": 0}
    act_c = {"reserve": 0, "fill": 0, "other": 0}
    for arm in ARMS:
        b = _dict(books[arm], f"books.{arm}")
        st = _dict(b.get("state"), f"books.{arm}.state")
        pos = _dict(st.get("positions"), "positions")
        pend = _dict(st.get("pending"), "pending")
        eps = _list(st.get("episodes"), "episodes")
        acct = _dict(st.get("account"), "account")
        if type(acct.get("portfolio")) is not str or acct["portfolio"] != f"fx_comparison_{arm}":
            raise ValueError(f"portfolio mismatch for {arm}")
        net, wins = 0, 0
        for ep in eps:
            n = _int(_dict(ep, "episode").get("native_net"), "native_net")
            net += n
            wins += int(n > 0)
        dd = _int(b.get("worst_drawdown"), "worst_drawdown", 0)
        for ev in _list(b.get("events"), "events"):
            evd = _dict(ev, "event")
            es = _str(evd.get("status"), "event.status")
            er = evd.get("reason")
            if er is not None and type(er) is not str:
                raise ValueError("event.reason invalid")
            _int(evd.get("at"), "event.at", 0)
            if es in ("BLOCKED", "REJECTED"):
                ev_c[es.lower()] += 1
                rej[_code(er)] += 1
            else:
                ev_c["other"] += 1
        for act in _list(b.get("actions"), "actions"):
            ad = _dict(act, "action")
            an = _str(ad.get("action"), "action.action")
            _str(_dict(ad.get("result"), "action.result").get("status"), "action.result.status")
            act_c["reserve" if an == "RESERVE" else ("fill" if an == "FILL" else "other")] += 1
        rows.append({"arm": arm, "closed": len(eps), "open": len(pos), "pending": len(pend),
                     "wins": wins, "net_cents": net, "drawdown_cents": dd})
    reviews = _dict(s.get("reviews"), "reviews")
    rmod = {m: {"pass": 0, "veto": 0, "unavailable": 0, "expired": 0} for m in MODELS}
    for ref, rv in reviews.items():
        _str(ref, "review ref")
        rvd = _dict(rv, "review")
        rat = _int(rvd.get("at"), "review.at", 0)
        for m in MODELS:
            v = rvd.get(m)
            if v is None:
                continue
            vd = _dict(v, f"review.{m}")
            verd = _str(vd.get("verdict"), "verdict")
            if verd not in VERDICTS:
                raise ValueError("invalid verdict")
            vr, err = vd.get("reason"), vd.get("error")
            if (vr is not None and type(vr) is not str) or (err is not None and type(err) is not str):
                raise ValueError("vote reason/error invalid")
            _int(vd.get("finished_ms"), "finished_ms", rat)
            rl, el = (vr or "").lower(), (err or "").strip().lower()
            if el:
                rmod[m]["expired" if any(t in el for t in _EXP) else "unavailable"] += 1
            elif any(t in rl for t in _EXP):
                rmod[m]["expired"] += 1
            elif any(t in rl for t in _UNA) or vr in ("MISSING_CONTEXT", "NO_FEATURES", "TRIGGER_HISTORY", "MISSING_TRIGGER"):
                rmod[m]["unavailable"] += 1
            else:
                rmod[m]["pass" if verd == "PASS" else "veto"] += 1
    totals = {
        "closed": sum(r["closed"] for r in rows), "open": sum(r["open"] for r in rows),
        "pending": sum(r["pending"] for r in rows), "wins": sum(r["wins"] for r in rows),
        "net_cents": sum(r["net_cents"] for r in rows),
        "max_drawdown_cents": max(r["drawdown_cents"] for r in rows),
        "sum_drawdown_cents": sum(r["drawdown_cents"] for r in rows),
    }
    prov_r = (["status_not_stopped"] if status != "STOPPED" else []) + \
             (["open_positions"] if totals["open"] else []) + \
             (["pending_orders"] if totals["pending"] else [])
    ranking = [r["arm"] for r in sorted(
        (r for r in rows if r["closed"] > 0),
        key=lambda r: (-r["net_cents"], -r["wins"], r["drawdown_cents"], r["arm"]))]
    return {
        "version": 3, "status": status, "diagnostic_only": True, "order_authority": False,
        "realized_only": True, "started_ms": started, "updated_ms": updated, "end_ms": end,
        "started_utc": _utc(started), "updated_utc": _utc(updated), "end_utc": _utc(end),
        "as_of_utc": _utc(updated), "provisional": bool(prov_r), "provisional_reasons": prov_r,
        "rows": rows, "ranking": ranking, "totals": totals,
        "rejected_reasons": {k: rej[k] for k in sorted(rej)},
        "event_counts": ev_c, "action_counts": act_c,
        "reviews": {"count": len(reviews), "models": rmod},
    }

def reliability(prior, cutoff_ms):
    cut = _int(cutoff_ms, "cutoff_ms", 0)
    eq = {m: 0.25 for m in MODELS}
    if prior is None:
        return eq
    rep = build_report(prior)
    if (prior.get("reconciled") is not True or rep["status"] != "STOPPED"
            or rep["totals"]["open"] or rep["totals"]["pending"] or rep["updated_ms"] >= cut):
        return eq
    if any(e["at"] >= cut for b in prior["books"].values() for e in b["events"]):
        return eq
    for rv in prior["reviews"].values():
        if rv["at"] >= cut or any((rv.get(m) or {}).get("finished_ms", 0) >= cut for m in MODELS):
            return eq
    by_arm = {r["arm"]: r for r in rep["rows"]}
    raw = {m: (by_arm[a]["wins"] + 2.0) / (by_arm[a]["closed"] + 4.0) for m, a in MODEL_ARMS.items()}
    tot = sum(raw.values())
    return {m: float(raw[m] / tot) for m in MODELS}

def markdown(report):
    r = _dict(report, "report")
    if r.get("version") != 3 or r.get("diagnostic_only") is not True or r.get("order_authority") is not False:
        raise ValueError("invalid report")
    tag = " [PROVISIONAL]" if r["provisional"] else ""
    t = r["totals"]
    lines = [
        f"# Overnight Diagnostic Brief{tag}",
        "",
        f"{r['status']} as of {r['as_of_utc']} · Session from {r['started_utc']} to {r['end_utc']}",
        "",
        "Paper research only. No order authority. Realized results only. No promise of edge.", "",
    ]
    if r["provisional"]:
        lines.append(f"Provisional results due to {', '.join(r['provisional_reasons'])}")
    lines += [
        "",
        f"Across all books, {t['closed']} trades closed with {t['wins']} wins. "
        f"{t['open']} remain open and {t['pending']} are pending. "
        f"Combined realized net was {t['net_cents']} cents. "
        f"The largest individual drawdown was {t['max_drawdown_cents']} cents.",
        "",
        f"Ranking by closed results · {', '.join(r['ranking']) if r['ranking'] else 'none'}",
        "",
        "| Arm | Closed | Open | Pending | Wins | Net (c) | DD (c) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in r["rows"]:
        lines.append(f"| {row['arm']} | {row['closed']} | {row['open']} | {row['pending']} | {row['wins']} | {row['net_cents']} | {row['drawdown_cents']} |")
    rej_s = ", ".join(f"{k} ({v})" for k, v in r["rejected_reasons"].items()) or "none"
    lines += ["", f"Blocked or rejected · {rej_s}", "", "## Reviews", "",
              "| Model | Pass | Veto | Unavailable | Expired |", "| --- | ---: | ---: | ---: | ---: |"]
    for m, c in r["reviews"]["models"].items():
        lines.append(f"| {m} | {c['pass']} | {c['veto']} | {c['unavailable']} | {c['expired']} |")
    return "\n".join(lines)
