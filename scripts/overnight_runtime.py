"""Only the opt-in V3 path imports these helpers. No broker adapters."""
from datetime import datetime, UTC
import json

from research_backend.app import paper_ledger as ledger
from research_backend.app.markets.contracts import digest
from scripts import overnight_model as model, overnight_policies as rules, overnight_report as report
from scripts.ai_history import save


def evaluate(book, record):
    if "quant" not in record:
        record["quant"] = model.vote(book.research["model"], record, book.at)
    arm = book.arm
    if arm not in rules.ARMS:
        return
    # Once issued, an approval cannot move later on every tick. Recheck J
    # independently because another pair could have used the portfolio budget.
    if arm in record and (arm != "J" or record[arm]["verdict"] != "PASS"):
        return
    state = book.state
    amount, capital = state["risk_held"], state["account"]["capital"]
    risk = dict(open=len(state["positions"]), pending=len(state["pending"]),
                unpriced=amount is None or any(p["unpriced"] for p in state["positions"].values()),
                gross_risk_bps=((amount or 0)*10000 + capital-1)//capital)
    vote = rules.decide(arm, record, now_ms=book.at, risk=risk, weights=book.research["weights"])
    if vote and (arm not in record or vote["verdict"] != "PASS"):
        record[arm] = vote


def reconcile(session, *, protection=False):
    """Re-execute the paper ledger using only archived receipts, without querying providers."""
    if (session["version"] != 3 or session["order_authority"] is not False
            or session["diagnostic_only"] is not True or list(session["books"]) != list(report.ARMS)):
        raise ValueError("Wrong overnight profile")
    frozen = session.get("research") or {}
    if not protection and frozen.get("pin") != digest([frozen.get("model"), frozen.get("weights")]):
        raise ValueError("Model pin changed")
    for arm, book in session["books"].items():
        account = dict(session["config"]["account"], portfolio="fx_comparison_"+arm)
        stamp = session["started_ms"]
        state = ledger._initial(account, stamp)
        targets = {}
        for row in book["actions"]:
            if not stamp <= row["at"] <= session["updated_ms"] or row["action"] not in {
                    "RESERVE", "FILL", "EXPIRE", "UNPRICE", "CANCEL"}:
                raise ValueError("Invalid receipt sequence")
            stamp = row["at"]
            if row["action"] == "RESERVE" and row["result"]["status"] == "RESERVED":
                targets[row["result"]["reservation"]] = row["data"]["target"]
            if row["action"] == "RESERVE" and not protection:
                setup = session["reviews"][row["setup_id"]]
                facts, bars = setup["facts"], setup["formation"]
                quote = row["data"]["quote"]
                identity = quote["identity"]
                ref = digest([identity, facts["close_ms"], digest(bars), facts["side"]])
                if (ref != row["setup_id"] or [b["bid"] for b in bars] != facts["bars"]
                        or row["data"]["side"] != facts["side"]
                        or book["slots"][identity]["definition"]["symbol"] != facts["symbol"]
                        or bars[-1]["end_ms"] != facts["close_ms"]):
                    raise ValueError("Reservation setup mismatch")
                from scripts.ai_comparison import ALL_ARMS
                for reviewer in ALL_ARMS[arm]:
                    vote = setup.get(reviewer, {})
                    when = vote.get("finished_ms")
                    if (vote.get("verdict") != "PASS" or "error" in vote or type(when) is not int
                            or not setup["at"] <= when <= quote["observed_ms"] <= stamp
                            or (arm in rules.ARMS and when == quote["observed_ms"])):
                        raise ValueError("Reservation approval mismatch")
                if not setup["at"] <= stamp < setup["facts"]["close_ms"] + 60000:
                    raise ValueError("Reservation outside setup window")
            state, result = ledger._effect(state, row["action"], row["data"], stamp, row["evidence"])
            if digest(result) != digest(row["result"]):
                raise ValueError(f"Receipt mismatch in {arm}")
        if digest(state) != digest(book["state"]):
            raise ValueError(f"Ledger mismatch in {arm}")
        active = state["positions"] | state["pending"]
        held = {k: s["reservation"] for k, s in book["slots"].items() if s["reservation"] is not None}
        if (len(held) != len(active)
                or any(held.get(p["item"]["identity"]) != rid or
                       book["slots"][p["item"]["identity"]].get("target") != targets[rid]
                       for rid, p in active.items())):
            raise ValueError(f"RECONCILIATION_REQUIRED · reservation slots in {arm}")
        if session["status"] == "STOPPED" and (state["positions"] or state["pending"]):
            raise ValueError("Unresolved exposure")
    return dict(session, reconciled=not protection)


def freeze(base, at):
    """Only read settled sessions with a strictly earlier UTC date and publication."""
    day = datetime.fromtimestamp(at/1000, UTC).date().isoformat()
    prior, rows = None, []
    for path in sorted(base.glob("????-??-??/book.json")):
        if path.parent.name >= day:
            continue
        session = json.loads(path.read_bytes())
        if session["status"] == "STOPPED" and session["updated_ms"] < at:
            prior = reconcile(session)
            rows.extend(model.examples(prior))
    from scripts.overnight_discovery import discover
    fitted, weights = model.fit(rows, at), report.reliability(prior, at)
    fitted["discovery"] = discover(rows, at)
    return dict(model=fitted, weights=weights, pin=digest([fitted, weights]))


def publish(folder):
    from scripts.ai_comparison import outcomes
    session = reconcile(json.loads((folder/"book.json").read_bytes()))
    brief = report.build_report(session)
    summary = outcomes(session)
    for row, results in zip(brief["rows"], summary["rows"], strict=True):
        for field in ("missed_winners", "avoided_losses", "skipped_baseline_net_cents"):
            row[field] = results[field]
    brief["model"] = session["research"]["model"]["status"]
    brief["reconciled"] = True
    brief["discovery"] = session["research"]["model"]["discovery"]
    text = report.markdown(brief)
    study = brief["discovery"]
    text += f"\n\nPrior-only screen · {study['status']} · candidate {study['selected'] or 'none'}\n"
    text += "\n\n## Baseline opportunities\n\n"
    text += "Missed winners and avoided losses use closed A trades on the same pair and minute.\n\n"
    text += "| Book | Missed winners | Avoided losses | Skipped net (USD cents) |\n|---|---:|---:|---:|\n"
    for row in brief["rows"]:
        text += (f"| {row['arm']} | {row['missed_winners']} | {row['avoided_losses']} "
                 f"| {row['skipped_baseline_net_cents']} |\n")
    tmp = folder/"morning.md.tmp"
    tmp.write_text(text, encoding="utf8")
    tmp.replace(folder/"morning.md")
    save(folder/"morning.json", brief)
    return brief
