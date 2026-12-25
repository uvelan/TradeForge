# scripts/overnight_exports.py
from __future__ import annotations

import csv, hashlib, io, json, math, re
from datetime import datetime, timezone
from pathlib import Path

PAIRS = frozenset({"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"})
REVIEWERS = ("gemma", "ml", "bonsai", "quant")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,47}$")
FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")
LIMITATIONS = (
    "offline_export_only_no_engine_run",
    "sampled_quotes_only_no_ticks_or_volume",
    "labels_from_closed_book_a_episodes_only",
    "missing_labels_left_empty_not_imputed",
)


def _chk(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


def _is_int(v: object) -> bool:
    return type(v) is int


def _is_num(v: object) -> bool:
    return (type(v) is int or type(v) is float) and math.isfinite(v)


def _safe_str(v: object, limit: int = 128) -> str:
    _chk(type(v) is str and 0 < len(v) <= limit, "bad string")
    _chk(not v.startswith(FORMULA_PREFIX) and not any(c in v for c in "\r\n\x00"), "unsafe string")
    return v


def _hex64(v: object) -> str:
    _chk(type(v) is str and HEX64_RE.fullmatch(v) is not None, "bad hex64")
    return v


def _utc(ms: int) -> str:
    _chk(_is_int(ms) and ms >= 0, "bad epoch ms")
    return f"{datetime.fromtimestamp(ms // 1000, tz=timezone.utc):%Y-%m-%dT%H:%M:%S}.{ms % 1000:03d}Z"


def _csv_bytes(header: tuple[str, ...], rows: list[tuple[object, ...]]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _book_a_labels(session: dict, updated_ms: int) -> dict[str, tuple[int, int]]:
    books = session.get("books")
    _chk(isinstance(books, dict), "bad books")
    book_a = books.get("A")
    if book_a is None:
        return {}
    _chk(isinstance(book_a, dict), "bad book A")
    actions = book_a.get("actions", [])
    state = book_a.get("state", {})
    _chk(isinstance(actions, list) and isinstance(state, dict), "bad book A state")
    episodes = state.get("episodes", [])
    _chk(isinstance(episodes, list), "bad episodes")
    res_to_sid: dict[str, str] = {}
    seen_sids: set[str] = set()
    for act in actions:
        _chk(isinstance(act, dict), "bad action")
        if act.get("action") != "RESERVE":
            continue
        res = act.get("result")
        _chk(isinstance(res, dict), "bad result")
        if res.get("status") != "RESERVED":
            continue
        sid = _hex64(act.get("setup_id"))
        rid = _safe_str(res.get("reservation"))
        _chk(rid not in res_to_sid and sid not in seen_sids, "duplicate reservation")
        res_to_sid[rid] = sid
        seen_sids.add(sid)
    from scripts.overnight_model import availability
    receipts = availability(book_a)
    labels: dict[str, tuple[int, int]] = {}
    for ep in episodes:
        _chk(isinstance(ep, dict), "bad episode")
        closed_ms = ep.get("closed_ms")
        if closed_ms is None:
            continue
        _chk(_is_int(closed_ms) and 0 <= closed_ms <= updated_ms, "bad closed_ms")
        rid = _safe_str(ep.get("reservation"))
        net = ep.get("native_net")
        _chk(_is_int(net), "bad native_net")
        received = receipts.get((rid, ep.get("final_fill")))
        _chk(_is_int(received) and closed_ms <= received <= updated_ms, "missing close receipt")
        if rid in res_to_sid:
            sid = res_to_sid[rid]
            _chk(sid not in labels, "duplicate episode label")
            _chk(closed_ms >= session["reviews"][sid]["at"], "close before setup")
            labels[sid] = (received, net)
    return labels


def export(session: dict, folder: Path) -> dict:
    _chk(isinstance(session, dict), "bad session")
    _chk(session.get("version") == 3 and session.get("diagnostic_only") is True and session.get("order_authority") is False, "bad header")
    _chk(session.get("status") == "STOPPED" and session.get("reconciled") is True,
         "export requires a reconciled, stopped session")
    _chk(isinstance(session.get("books"), dict) and bool(session["books"]), "bad books")
    for book in session["books"].values():
        state = book.get("state") if isinstance(book, dict) else None
        _chk(isinstance(state, dict) and not any(state.get(k) for k in ("pending", "positions", "unsettled")),
             "unsettled exposure")
    started_ms, updated_ms = session.get("started_ms"), session.get("updated_ms")
    _chk(_is_int(started_ms) and _is_int(updated_ms) and 0 <= started_ms <= updated_ms, "bad session window")
    reviews = session.get("reviews")
    _chk(isinstance(reviews, dict), "bad reviews")
    labels = _book_a_labels(session, updated_ms)
    qlib_items, ev_items, quote_items = [], [], []
    labeled = 0
    for ref, rev in sorted(reviews.items()):
        _hex64(ref)
        _chk(isinstance(rev, dict), "bad review")
        at = rev.get("at")
        facts = rev.get("facts")
        _chk(_is_int(at) and isinstance(facts, dict), "bad review facts")
        sym, side = facts.get("symbol"), facts.get("side")
        _chk(sym in PAIRS and side in ("BUY", "SELL"), "bad symbol or side")
        close_ms, quote_ms = facts.get("close_ms"), facts.get("quote_ms")
        _chk(_is_int(close_ms) and _is_int(quote_ms) and 0 <= close_ms <= quote_ms <= at <= updated_ms and at >= started_ms, "time leakage")
        bid, ask, low, high, spread = (facts.get(k) for k in ("bid", "ask", "low", "high", "spread"))
        _chk(all(_is_num(x) for x in (bid, ask, low, high, spread)) and bid <= ask and low <= high and spread >= 0, "bad quote")
        bars = facts.get("bars")
        _chk(isinstance(bars, list) and len(bars) == 3, "bad bars")
        parsed_bars = []
        for b in bars:
            _chk(isinstance(b, dict), "bad bar")
            o, h, l, c = (b.get(k) for k in ("open", "high", "low", "close"))
            _chk(all(_is_int(x) for x in (o, h, l, c)) and l <= o <= h and l <= c <= h, "bad bar ohlc")
            parsed_bars.append((o, h, l, c))
        d = 1 if side == "BUY" else -1
        base = parsed_bars[0][0]
        dir_bars = [{"open": d * (o - base), "high": d * ((l if d < 0 else h) - base), "low": d * ((h if d < 0 else l) - base), "close": d * (c - base)} for o, h, l, c in parsed_bars]
        rev_out: dict[str, dict[str, str]] = {}
        for rk in REVIEWERS:
            if rk not in rev or rev[rk] is None:
                continue
            r = rev[rk]
            _chk(isinstance(r, dict), "bad reviewer")
            fin = r.get("finished_ms")
            reason = r.get("reason")
            _chk(_is_int(fin) and at <= fin <= updated_ms, "bad finished_ms")
            _chk(r.get("verdict") in ("PASS", "SKIP"), "bad verdict")
            _chk(type(reason) is str and CODE_RE.fullmatch(reason) is not None, "bad reason code")
            rev_out[rk] = {"finished_at": _utc(fin), "reason": reason}
        if ref in labels:
            closed_ms, net = labels[ref]
            _chk(closed_ms >= at, "label time leakage")
            label_val: object = net
            avail_utc = _utc(closed_ms)
            labeled += 1
        else:
            label_val, avail_utc = "", ""
        qlib_items.append(((at, sym, ref), (_utc(at), sym, d * (parsed_bars[2][3] - base), d * (high - low), spread, label_val, avail_utc)))
        ev_items.append(((at, ref), {"setup_id": ref, "symbol": sym, "side": side, "at_utc": _utc(at), "bars": dir_bars, "reviewers": rev_out}))
        quote_items.append(((quote_ms, sym, bid, ask, spread, ref), (_utc(quote_ms), sym, bid, ask, spread, "sampled_observation", "sampled_quote_only_no_tick_stream_or_volume")))
    qlib_bytes = _csv_bytes(("datetime", "instrument", "signed_impulse", "signed_gap", "spread", "label", "label_available_at"), [r for _, r in sorted(qlib_items)])
    ev_bytes = "".join(json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n" for _, r in sorted(ev_items)).encode("utf-8")
    quote_bytes = _csv_bytes(("ts_event", "instrument", "bid_price", "ask_price", "spread", "quote_kind", "limitation"), [r for _, r in sorted(quote_items)])
    payloads = {"qlib_features.csv": qlib_bytes, "trading_agents_evidence.jsonl": ev_bytes, "nautilus_quotes.csv": quote_bytes}
    counts = {"reviews": len(reviews), "qlib_rows": len(qlib_items), "labeled_rows": labeled, "unlabeled_rows": len(qlib_items) - labeled, "evidence_rows": len(ev_items), "quote_rows": len(quote_items)}
    files = {name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "rows": counts["qlib_rows"]} for name, data in payloads.items()}
    manifest = {"version": 3, "diagnostic_only": True, "order_authority": False, "engine_executed": False, "counts": counts, "limitations": list(LIMITATIONS), "files": files}
    payloads["manifest.json"] = (json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")
    target = Path(folder)
    _chk(not target.is_symlink() and not target.exists(), "folder must be new")
    _chk(target.parent.is_dir(), "parent missing")
    root = target.resolve()
    root.mkdir(parents=False, exist_ok=False)
    for name, data in payloads.items():
        out = root / name
        _chk(not out.is_symlink() and out.resolve().parent == root, "unsafe output path")
        out.write_bytes(data)
    return manifest
