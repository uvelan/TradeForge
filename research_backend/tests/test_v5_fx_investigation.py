import json
from copy import deepcopy
from uuid import uuid4

import pytest
from test_paper_baselines import GAP, item
from test_paper_baselines import snapshot as native
from test_v5_fx_collect import batch
from test_v5_fx_identity import fact, snapshot, source

from research_backend.app.fx_news.collect import Journal, Lease
from research_backend.app.fx_news.read import Access, Quotes, Tick
from research_backend.app.investigations import forex as lf
from research_backend.app.markets.contracts import digest
from research_backend.app.research_agent import Task
from research_backend.app.research_agent.forex import ForexCoordinator
from research_backend.app.research_agent.ledger import FixtureStore
from research_backend.app.research_tools import Request
from scripts import ai_comparison


def recorded(model, payload):
    row = json.loads(payload)
    if row["phase"] == "planner":
        return json.dumps({"request": row["options"]}).encode()
    return json.dumps(dict(facts=row["facts"][:8], contrary="recomputed", conclusion="wait")).encode()


class Trial:
    def __init__(self, bid=112000, ask=112010, position=4):
        self.instrument = item()
        self.assessment = native(self.instrument, GAP)
        t = self.cut = self.assessment["at_ms"]
        self.now = t + 5
        snap = self.snap = snapshot(position=position, cutoff=t).model_copy(update={"expires_ms": t + 100000})

        def tick(age, b, a):
            return Tick(at_ms=t - age, available_ms=t - age, committed=1, bid=b, ask=a)

        self.quotes = Quotes(
            snapshot=snap,
            feed="d" * 64,
            digits=5,
            before=tick(5000, 112000, 112005),
            after=tick(2000, bid, ask),
            peer="USDJPY",
            comparison=tick(6000, 145000, 145005),
            max_age_ms=3000,
        )
        self.books = tuple(
            lf.Book(
                family=family,
                arm=key,
                cutoff_ms=t,
                cost_minor=3,
                unpriced=key == "F",
                receipt=digest([family, key, t]),
                votes=tuple(
                    lf.Vote(reviewer=reviewer, verdict="PASS", reason="OK", finished_ms=t - 2000) for reviewer in names
                ),
            )
            for family, arms in (("six", ai_comparison.ARMS), ("twelve", ai_comparison.ALL_ARMS))
            for key, names in arms.items()
        )
        self.grant = Access(
            snapshot=snap,
            enabled=True,
            reconciled=True,
            model=True,
            native_base="unknown",
            native_quote="blocked",
            expires_ms=snap.expires_ms,
            current_sources=frozenset({"USDofficial"}),
            historical_sources=frozenset({"USDofficial"}),
            quote_digest=digest(self.quotes.model_dump(mode="json")),
        )
        lease = Lease(
            profile=snap.profile, source="USDofficial", owner=uuid4(), epochs=snap.epochs, expires_ms=t + 100000
        )
        self.journal = Journal(
            snap.profile,
            (source().model_copy(update={"until_ms": t + 100000}),),
            lambda _: lease,
            lambda *_: True,
            self.clock,
        )
        self.journal.observe(lease, batch(pos=2, ms=t - 20, facts=(fact(pos=2, ms=t - 20),)))
        self.journal.observe(
            lease,
            batch(
                scan="next",
                pos=4,
                ms=t,
                facts=(fact(pos=4, ms=t, value=14, version="v2", status="amended", previous="v1"),),
            ),
        )
        self.pin = lf.fingerprint(self.instrument, self.assessment, self.quotes, self.books)
        refs = tuple(
            Request(
                snapshot=snap,
                tool=k,
                purpose="research",
                reference=snap.id if k == "macro" else self.pin,
                subject=snap.scope.subject,
            )
            for k in ("macro", "spread", "peer")
        )
        task = Task(
            snapshot=snap, case="gap", portfolio="demo", version=1, model="saved", references=refs, deadline=t + 90000
        )
        self.co = ForexCoordinator(task, FixtureStore(), lambda _: True, self.clock)

    def clock(self):
        return self.now

    def run(self, fixture=recorded):
        return lf.investigate(
            self.co,
            self.journal,
            lambda _: self.grant,
            self.clock,
            instrument=self.instrument,
            assessment=self.assessment,
            quotes=self.quotes,
            books=self.books,
            pin=self.pin,
            fixture=fixture,
        )


def test_real_gap_reconstruction_native_clocks_and_same_cut_revisions():
    trial = Trial()
    original = deepcopy(trial.assessment)
    note = trial.run()
    assert (note.result.decision, note.result.cause) == ("investigate", "incomplete")
    assert (note.result.calls, note.result.reads) == (1, 3)
    assert note.gap == "BUY" and note.evidence.attribution == "unresolved"
    assert note.movement == "spread_only" and note.evidence.movement.peer_state == "stale"
    assert note.evidence.gate == "blocked" and note.evidence.quote.releases[0].latest_actual == 14
    assert Trial(position=2).run().evidence.quote.releases[0].latest_actual == 12
    assert len(note.books) == 18 and tuple(b.original for b in note.books) == trial.books
    assert [b.timing for b in note.books] == ["reviewed"] * 12 + ["waiting"] * 6
    assert not note.retrospective and trial.assessment == original
    assert trial.run() == note


def test_all_native_gates_clear_and_complete_cells_reach_synthesis():
    from research_backend.app.fx_news.collect import CHANNELS

    trial = Trial()
    sources = tuple(
        source(kind, ccy).model_copy(update={"until_ms": trial.snap.expires_ms})
        for kind in CHANNELS
        for ccy in ("EUR", "USD")
    )
    leases = {
        s.id: Lease(
            profile=trial.snap.profile,
            source=s.id,
            owner=uuid4(),
            epochs=trial.snap.epochs,
            expires_ms=trial.snap.expires_ms,
        )
        for s in sources
    }
    trial.journal = Journal(trial.snap.profile, sources, leases.get, lambda *_: True, trial.clock)
    for s in sources:
        trial.journal.observe(leases[s.id], batch(s.channel, s.currency, ms=trial.cut))
    trial.grant = trial.grant.model_copy(
        update=dict(
            native_quote="clear",
            native_base="clear",
            historical_sources=frozenset(leases),
            current_sources=frozenset(leases),
        )
    )
    note = trial.run()
    assert note.evidence.gate == "clear"
    assert (note.result.decision, note.result.calls, note.result.reads) == ("wait", 3, 3)


@pytest.mark.parametrize("bid,ask,state", [(112001, 112011, "repricing"), (111999, 112009, "disagreement")])
def test_sides_never_imply_macro_attribution(bid, ask, state):
    note = Trial(bid, ask).run()
    assert note.movement == state and note.evidence.attribution == "unresolved"


def test_display_alone_is_not_model_use_and_expiry_cannot_be_reset():
    trial = Trial()
    trial.grant = trial.grant.model_copy(update={"model": False})
    with pytest.raises(PermissionError):
        trial.run(lambda *_: pytest.fail("model access"))
    trial = Trial()
    trial.now += 60000
    assert trial.run().retrospective
    trial.now = trial.co.task.deadline
    with pytest.raises(PermissionError):
        trial.run()


def test_changed_receipt_or_omitted_book_denied_and_missing_model_abstains():
    trial = Trial()
    trial.books = trial.books[:-1]
    with pytest.raises(PermissionError):
        trial.run()
    trial = Trial()
    trial.assessment["at_ms"] += 1
    with pytest.raises(PermissionError):
        trial.run()
    assert Trial().run(None).result.decision == "insufficient"
