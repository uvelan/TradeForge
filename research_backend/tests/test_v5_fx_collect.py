from uuid import uuid4

import pytest
from test_v5_fx_identity import fact, snapshot, source

from research_backend.app.fx_news.collect import CHANNELS, Journal, Lease, Page


class Fixture:
    def __init__(self):
        sources = tuple(source(kind, currency) for currency in ("EUR", "USD") for kind in CHANNELS)
        self.leases = {
            s.id: Lease(profile="forex", source=s.id, owner=uuid4(), epochs=snapshot().epochs, expires_ms=200)
            for s in sources
        }
        self.prove = lambda *_: True
        self.book = Journal("forex", sources, self.leases.get, lambda *a: self.prove(*a), lambda: 120)

    def observe(self, page):
        return self.book.observe(self.leases[page.source], page)


def batch(channel="official", currency="USD", ms=100, pos=3, facts=(), **updates):
    data = dict(
        source=currency + channel,
        delivery=uuid4(),
        scan="s",
        page=1,
        expected=1,
        start_ms=0,
        through_ms=ms,
        committed=pos,
        sealed_ms=ms,
        state="verified",
        facts=facts,
    )
    return Page(**(data | updates))


def test_page_fault_before_and_after_commit_retry_stale_and_changed_delivery():
    f = Fixture()
    page = batch(expected=2)
    f.prove = lambda *_: False
    with pytest.raises(PermissionError):
        f.observe(page)
    f.prove = lambda *_: True
    assert f.observe(page)
    assert not f.observe(page)
    assert f.book.leg(snapshot(), "USD", "clear").coverage[1].state == "partial"
    with pytest.raises(ValueError):
        f.observe(page.model_copy(update={"expected": 1}))
    with pytest.raises(ValueError):
        f.observe(batch(page=3, expected=3, pos=4))
    old = f.leases[page.source]
    f.leases[page.source] = old.model_copy(update={"owner": uuid4()})
    with pytest.raises(PermissionError):
        f.book.observe(old, page)
    assert f.observe(batch(page=2, expected=2, pos=4))
    assert f.book.leg(snapshot(), "USD", "clear").coverage[1].state == "complete"


def test_stop_during_seal_does_not_block_other_currency():
    f = Fixture()

    def stop(lease, _):
        del f.leases[lease.source]
        return True

    f.prove = stop
    with pytest.raises(PermissionError):
        f.observe(batch())
    f.prove = lambda *_: True
    for channel in CHANNELS:
        f.observe(batch(channel, "EUR"))
    for pair in ("EURUSD", "USDEUR"):
        assert f.book.leg(snapshot(pair), "USD", "clear").gate == "unknown"
        assert f.book.leg(snapshot(pair), "EUR", "blocked").gate == "blocked"
        assert f.book.leg(snapshot(pair), "EUR", "clear").gate == "clear"
        assert f.book.leg(snapshot(pair), "EUR", "unknown").gate == "unknown"


def test_reschedule_and_unknown_actual_are_separate_from_wire_and_calendar():
    f = Fixture()
    first = fact("schedule", 1, 30, value=40)
    update = fact("schedule", 2, 50, value=80, status="amended", version="v2", previous="v1")
    f.observe(batch("calendar", ms=30, pos=1, facts=(first,)))
    f.observe(batch("calendar", ms=50, pos=2, facts=(update,), scan="s2"))
    f.observe(batch("wire", state="delayed"))
    assert f.book.leg(snapshot(cutoff=45), "USD", "clear").delayed == (first.event,)
    assert not f.book.leg(snapshot(cutoff=55), "USD", "clear").expected
    leg = f.book.leg(snapshot(), "USD", "clear")
    assert leg.coverage[2].state == "delayed" and leg.delayed == (first.event,)
    f.observe(batch(facts=(fact(ms=100),)))
    assert not f.book.leg(snapshot(), "USD", "clear").delayed
    assert f.book.leg(snapshot(position=2), "USD", "clear").delayed == (first.event,)


def test_unsealed_currency_or_commit_and_wrong_scope_rejected():
    f = Fixture()
    for page in (
        batch(facts=(fact(ms=99),)),
        batch(facts=(fact(ms=100, currency="EUR"),)),
        batch(facts=(fact(ms=100, pos=2),)),
    ):
        with pytest.raises(ValueError):
            f.observe(page)
    with pytest.raises(PermissionError):
        f.book.leg(snapshot(), "JPY", "clear")
