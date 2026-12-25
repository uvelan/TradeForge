"""A research-only, deterministic execution journal for preregistered synthetic tapes."""
from fastapi import APIRouter
from pydantic import Field

from .. import research_book as book
from . import research_execution as execution, research_trials as trials
from .company_evidence import Digest
from .contracts import Input, check, digest
from .research_costs import ResearchTariff

router = APIRouter(prefix="/experiments")
RULE = digest("research-execution-v2")


class Design(Input):
    protocol: trials.Protocol
    tape_digest: Digest
    limits: book.Limits
    requests: list[book.Request] = Field(min_length=1, max_length=12)
    tariffs: list[ResearchTariff] = Field(default_factory=list, max_length=64)


class Tapes(Input):
    quotes: dict[str, list[execution.Quote]] = Field(min_length=1, max_length=12)


def specification(spec):
    return digest([RULE, spec.limits.model_dump(), [r.model_dump() for r in spec.requests], spec.tape_digest])


@router.post("/register")
def preregister(spec: Design):
    p = spec.protocol
    check(len(p.variants) == 1 and p.feed == "SYNTHETIC", "Register one synthetic strategy per execution book")
    check(p.strategy == specification(spec) and p.costs == digest([t.model_dump() for t in spec.tariffs]),
          "Execution, reservations or costs differ from the frozen design", 409)
    plans = [req.plan for req in spec.requests]
    check(len({item.decision_ms for item in plans}) == 1 and len({item.decision_id for item in plans}) == len(plans),
          "Use a single decision clock and unique identifiers")
    check(sorted((o.symbol, o.cutoff, o.end) for o in p.opportunities) ==
          sorted((plan.symbol, plan.decision_ms, plan.close_ms) for plan in plans), "Panel mismatch")
    return dict(trial=trials.register(p), order_authority=False)


@router.post("/{key}/replay")
def replay_book(key: Digest, spec: Design, tapes: Tapes):
    registered = trials.inspect(key)
    check(spec.tape_digest == digest(tapes.model_dump()), "Quote tape differs from registration", 409)
    check(spec.protocol.model_dump() == registered["protocol"] and spec.protocol.strategy == specification(spec)
          and spec.protocol.costs == digest([t.model_dump() for t in spec.tariffs]), "Design changed", 409)
    check(set(tapes.quotes) == {r.plan.decision_id for r in spec.requests}
          and sum(map(len, tapes.quotes.values())) <= 220, "Supply up to 220 quote updates per batch")
    book_id = "trial-" + key
    def evaluate(name, protocol):
        book.open_book(book_id, spec.limits)
        state = book.reserve(book_id, spec.requests)
        # One monotone clock for the portfolio. Never settle one order in full
        # before applying an earlier fill on its simultaneous peer.
        events = []
        for req in spec.requests:
            choice = req.plan.decision_id
            tape = tapes.quotes[choice]
            check(all(a.at_ms < b.at_ms for a, b in zip(tape, tape[1:]))
                  and all(req.plan.decision_ms <= q.at_ms < req.plan.close_ms for q in tape),
                  "Unordered or out-of-session quotes")
            events.extend((q.at_ms, choice, n) for n, q in enumerate(tape, 1))
            events.append((req.plan.close_ms, choice, len(tape)))
        for at, choice, n in sorted(events):
            if state["orders"][choice]["status"] in ("RESERVED", "OPEN"):
                state = book.execute(book_id, choice, tapes.quotes[choice][:n], spec.tariffs, through_ms=at)
        return dict(status="MEASURED", reason="Synthetic quotes only", receipt=state["head"])
    trials.consume(key, evaluate)
    return journal(key)


@router.get("/{key}")
def journal(key: Digest):
    record = trials.inspect(key)
    outcome = record["result"]
    state = None
    if outcome:
        receipts = [result["receipt"] for result in outcome["results"].values() if result["receipt"]]
        if receipts:
            state = book.snapshot("trial-" + key)
            check(receipts == [state["head"]], "Execution journal changed", 409)
    return dict(trial=record, book=state, order_authority=False, promotion="BLOCKED")
