import ast
from pathlib import Path

import pytest

from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot
from research_backend.app.india_workspace import CONTROL, Action, Bar, Listing, Session, chain


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_dated_chain(venue):
    snap = Snapshot(
        scope=Scope(venue=venue, subject="company", horizon="swing", cutoff_ms=220),
        profile="india",
        principal="review",
        id="cut",
        position=22,
        epochs=Epochs(**dict.fromkeys(Epochs.model_fields, 1)),
        expires_ms=230,
    )
    common = dict(venue=venue, source="archive", committed=1, known_ms=1)
    stock = Listing(
        **common,
        issuer="company",
        isin=CONTROL[4][1],
        symbol="ITC",
        exchange_id="list",
        series="EQ",
        sector="sector",
        starts_ms=1,
        ends_ms=300,
        status="active",
        membership="control",
        tick=1,
        lot=1,
    )
    days = tuple(Session(**common, close_ms=i * 10, trading=i != 4) for i in range(1, 22))
    rows = tuple(
        Bar(
            **(common | dict(known_ms=d.close_ms + 1)),
            exchange_id="list",
            close_ms=d.close_ms,
            opening=101,
            high=103,
            low=98,
            close=101,
            volume=0,
            fees_paise=7,
            tariff="v1",
            actions_verified=True,
        )
        for d in days
        if d.trading
    )
    split = Action(**common, issuer="company", event="split", effective_ms=150, before=1, after=2)

    def read(listing=stock, bars=rows, action=split):
        return chain(snap, (listing,), days, bars, (action,))

    result = read()
    assert result.status == "ready" and len(result.rows) == 20 and result.rows[0].volume == 0
    assert result.adjusted[0] == (101, 2) and result.adjusted[-1] == (101, 1) and rows[0].close == 101
    assert read(action=split.model_copy(update=dict(committed=23))).adjusted[0] == (101, 1)
    assert read(bars=rows[1:]).missing == (10,)
    assert read(bars=rows + (rows[0],)).status == "incomplete"
    assert read(bars=(rows[0].model_copy(update=dict(known_ms=221)),) + rows[1:]).missing == (10,)
    for change in (
        dict(status="delisted"),
        dict(status="suspended"),
        dict(lot=2),
        dict(series="BE"),
        dict(membership="outside"),
    ):
        assert read(stock.model_copy(update=change)).status == "excluded"
    assert read(stock.model_copy(update=dict(ends_ms=220))).status == "unresolved"
    with pytest.raises(ValueError):
        chain(snap, (stock,), days + days, rows, ())


def test_preserved_ten_without_loading_a_provider():
    code = (Path(__file__).resolve().parents[2] / "scripts/india_upstox.py").read_text("utf-8")
    listings = next(
        node
        for node in ast.parse(code).body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "LISTINGS"
    )
    assert len(CONTROL) == 10 and tuple(ast.literal_eval(listings.value).items()) == CONTROL
