from copy import deepcopy

import pytest
from test_v5_fx_investigation import Trial

from research_backend.app import forex_evidence as desk


def controls(cut, overnight):
    arms = "ABCDEFGHIJKL" if overnight else "ABCDEF"
    names = ("ml", "gemma", "bonsai", "quant") if overnight else ("ml", "gemma", "bonsai")
    return dict(
        version=3 if overnight else 2,
        updated_ms=cut,
        status="MONITORING",
        order_authority=False,
        diagnostic_only=True,
        ready=1,
        setups=1,
        reviewers={k: dict(count=1, approvals=1, errors=0, latency_ms=1) for k in names},
        rows=[
            dict(
                arm=k,
                attempts=1,
                fills=1,
                open=1,
                pending=0,
                closed=0,
                wins=0,
                net_cents=i,
                floating_cents=i,
                mark_ms=cut,
                drawdown_cents=1,
                latest=None,
            )
            for i, k in enumerate(arms)
        ],
    )


class Desk:
    def __init__(self):
        self.trial = Trial()
        s = self.trial
        self.note = s.run()
        self.exposure = desk.Exposure(
            snapshot=s.snap,
            portfolio="demo",
            native_currency="USD",
            base_units=1000,
            quote_units=-1120,
            realized_minor=100,
            unrealized_minor=None,
            swap_minor=None,
            cost_minor=12,
        )
        self.six, self.twelve = controls(s.cut, False), controls(s.cut, True)

    def pin(self):
        return desk.fingerprint(self.note, self.exposure, self.six, self.twelve)

    def read(self, pin=None):
        s = self.trial
        return desk.panel(
            s.co,
            self.note,
            self.exposure,
            six=self.six,
            twelve=self.twelve,
            pin=pin or self.pin(),
            journal=s.journal,
            access=lambda _: s.grant,
            clock_ms=s.clock,
            quotes=s.quotes,
        )


def test_offline_fx_desk_without_india_credentials_database_or_pooled_results(monkeypatch):
    from research_backend.app import db
    from research_backend.app.markets import providers

    def absent(*args, **kwargs):
        pytest.fail("India or runtime data dependency")

    for name in ("client", "load_kite", "read"):
        monkeypatch.setattr(providers, name, absent)
    monkeypatch.setattr(db, "transaction", absent)
    d = Desk()
    before = deepcopy((d.six, d.twelve))
    panel = d.read()
    assert len(panel.controls) == 18 and panel.controls[0].unpriced
    assert panel.controls[0].floating_cents is None and panel.controls[7].floating_cents == 1
    assert (
        panel.spread_points == 10
        and panel.peer_age_ms == 6000
        and panel.note.evidence.movement.orientation == "INVERSE"
    )
    assert panel.note.evidence.attribution == "unresolved" and panel.weekly == "OPEN"
    assert panel.exposure.quote_units == -1120 and panel.exposure.unrealized_minor is None
    assert (d.six, d.twelve) == before
    assert not panel.retrospective
    d.trial.now += 60000
    assert d.read().retrospective


def test_altered_book_foreign_currency_expired_or_withdrawn_access():
    d = Desk()
    old = d.pin()
    d.six["rows"][0]["net_cents"] = 999
    with pytest.raises(PermissionError):
        d.read(old)
    d.six["order_authority"] = True
    with pytest.raises(ValueError):
        d.read()
    d = Desk()
    d.exposure = d.exposure.model_copy(update={"native_currency": "INR"})
    with pytest.raises(PermissionError):
        d.read()
    d = Desk()
    d.trial.grant = d.trial.grant.model_copy(update={"model": False})
    with pytest.raises(PermissionError):
        d.read()
    d = Desk()
    d.trial.now = d.note.expires_ms
    with pytest.raises(PermissionError):
        d.read()
