"""Build a read-only report from synthetic inputs. No account or provider settings."""

import csv
import hashlib
import io
import json
from dataclasses import replace

from . import ownership, signals, study
from .ledger_contract import day
from .market import Listing, capacity, entry_batch, example, require, routes
from .replay import Calendar, Instruction, Observation, Opening, replay

PANEL = "c19b1be5a2c91fb09650bd78a41ab5d56d45a8f30521c0bb69a91369476a5b03"
HORIZONS = ("intraday", "swing", "ownership")
EPOCH = 1767240000000


def development(data):
    """Only the frozen 30 Dec control, supplied explicitly via stdin. No arbitrary files."""
    require(len(data) <= 500000 and hashlib.sha256(data).hexdigest() == PANEL, "unrecognized development input")
    variants = {}
    for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"))):
        parent = row["venue"], row["symbol"], row["signal"]
        arm = variants.setdefault(row["variant"], {})
        require(parent not in arm, "duplicate")
        arm[parent] = int(row["net_paise"])
    control = variants["time"]
    require(len(control) == 43 and all(a.keys() == control.keys() for a in variants.values()), "panel mismatch")
    return {
        name: dict(
            parents=len(rows), mean_delta_paise=round(sum(v - control[k] for k, v in rows.items()) / len(rows), 3)
        )
        for name, rows in sorted(variants.items())
    }


def comparison(row, horizon):
    """Same first ranked issuer, same generated path. Alternatives never share funding."""
    require(horizon in HORIZONS[:2] and row["score"] is not None and not row["exclusions"], "not screened")
    t = EPOCH
    legs = [Listing(row["issuer"], venue + "-SIM", venue, 5, row["sector"], "SIM-ISIN") for venue in ("NSE", "BSE")]
    quotes = [example(t - 5, row["price"] + 5 * n, leg) for n, leg in enumerate(legs)]
    fees = {leg.key: row["fees"] for leg in legs}
    selected = routes(entry_batch(quotes, legs, t, 1), fees)[row["issuer"]].listing
    opening = Opening(t, 10, t + 5000, row["stop"], row["limit"], row["price"])
    delay = 900000 if horizon == "intraday" else 86400000
    due = t + delay
    windows = [(t - 900000, t + 21600000)]
    if horizon == "swing":
        windows.append((due - 900000, due + 21600000))
    dates = (("2026-01-01", "2026-01-02"), ("2026-01-02", "2026-01-05"))
    calendar = Calendar(tuple(windows), dates, "synthetic-1")
    # A deterministic gap path exercises protection, not a statistical outcome.
    path = []
    for offset, ask in [
        (20, row["price"]),
        (delay - 500, row["stop"]),
        (delay - 200, row["stop"] - 5),
        (delay + 1, row["stop"] + 15),
        (delay + 100, row["stop"] + 20),
    ]:
        batch = tuple(example(t + offset, ask + 5 * j, leg) for j, leg in enumerate(legs))
        match = next(q for q in batch if q.listing == selected)
        path.append(Observation(t + offset + 3, match, batch))
    plan = Instruction(
        selected,
        day(t),
        opening,
        horizon,
        due,
        windows[-1][1],
        row["target"],
        row["fees"] // 2,
        row["fees"] - row["fees"] // 2,
        1,
        bar_end=t - 1000,
    )
    results = {}
    for arm in ("time", "stop", "bracket"):
        result = replay(replace(plan, variant=arm), path, calendar, legs)
        results[arm] = dict(
            exit=result["outcome"],
            cash=result["summary"]["cash"],
            outstanding=result["summary"]["outstanding"],
            hold=result["summary"]["held"],
            lock=result["summary"]["locked"],
            loss=result["summary"]["loss"],
            fees=row["fees"],
            journal=result["journal"],
        )
    return results


def build(data=None):
    screens = {h: signals.demo(h) for h in HORIZONS[:2]}
    screens["ownership"] = ownership.demo()
    runs = {}
    for horizon, rows in screens.items():
        for row in rows:
            row["eligible"] = bool(row.get("weight_bp")) if horizon == "ownership" else not row["exclusions"]
            price = round(row["price"] * 100) if horizon == "ownership" and row.get("price") else row.get("price")
            row["quote_example"] = {"NSE": price, "BSE": price + 5 if price else None}
            row["source_age_ms"] = row["cutoff"] - row["source_received_ms"] if "source_received_ms" in row else None
        if horizon != "ownership":
            chosen = next((row for row in rows if row["eligible"]), None)
            if chosen:
                runs[horizon] = dict(issuer=chosen["issuer"], arms=comparison(chosen, horizon))
    return dict(
        schema="india33/1",
        profile="synthetic",
        authority=False,
        allocation_paise=0,
        limit_paise=100000,
        screens=screens,
        runs=runs,
        qualification=study.demo(),
        capacity=[capacity(k) for k in (10, 30, 100, 200)],
        development=development(data) if data else None,
    )


def render(report, format):
    require(report["authority"] is False and report["allocation_paise"] == 0, "unexpected authority")
    if format == "json":
        return json.dumps(report, sort_keys=True, allow_nan=False, ensure_ascii=False)
    if format == "csv":
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["profile", "horizon", "issuer", "sector", "score", "eligible", "reason", "price_paise"])
        for h, rows in report["screens"].items():
            for r in rows:
                values = [
                    "synthetic",
                    h,
                    r["issuer"],
                    r["sector"],
                    r["score"],
                    r["eligible"],
                    r["reason"],
                    r["quote_example"]["NSE"],
                ]
                writer.writerow(
                    [
                        "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                        for v in values
                    ]
                )
        return stream.getvalue()
    if format == "md":
        lines = ["# TradeForge India v3.3", "", "Synthetic research only. No orders. New operating allocation ₹0.", ""]
        for h, rows in report["screens"].items():
            q = report["qualification"][h]
            lines.extend(
                [
                    f"## {h.title()} · {q['verdict']}",
                    "",
                    *q["reasons"],
                    "",
                    "| Issuer | Sector | Decision |",
                    "|---|---|---|",
                ]
            )
            lines.extend(f"| {r['issuer']} | {r['sector']} | {r['reason']} |" for r in rows)
            if h in report["runs"]:
                lines.extend(["", "### Synthetic exit comparison", ""])
                lines.extend(
                    f"- {k} · {v['exit']} · ₹{v['loss'] / 100:.2f} loss · ₹{v['lock'] / 100:.2f} locked"
                    for k, v in report["runs"][h]["arms"].items()
                )
            lines.append("")
        return "\n".join(lines)
    require(format == "html", "unknown export")
    from pathlib import Path

    template = Path(__file__).with_name("report.html").read_text(encoding="utf8")
    payload = json.dumps(
        dict(report, csv=render(report, "csv"), md=render(report, "md")), ensure_ascii=True, allow_nan=False
    ).replace("<", "\\u003c")
    return template.replace("__EVIDENCE__", payload)
