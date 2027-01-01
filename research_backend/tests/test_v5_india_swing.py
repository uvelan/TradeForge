import pytest
from test_v5_india_identity import listing, snapshot

from research_backend.app.india_workspace import Bar
from research_backend.app.swing_views import Day, Delivery, Opening, Peer, Rules, Settlement, Study, evaluate, screen


def bar(at, ref="ref", price=1000, volume=100):
    return Bar(
        venue="NSE",
        source="daily",
        known_ms=at + 1,
        committed=1,
        exchange_id=ref,
        close_ms=at,
        opening=price,
        high=price + 1,
        low=price - 1,
        close=price,
        volume=volume,
        fees_paise=2,
        tariff="base",
        actions_verified=True,
    )


def study(*, volume=150, price=1100):
    dates = tuple(range(10, 650, 10))

    def series(index):
        ref = f"ref{index}" if index else "ref"
        stock = listing(
            exchange_id=ref,
            issuer=f"peer{index}" if index else "issuer",
            isin=f"IN{index}",
            symbol=f"L{index}",
            ends_ms=10000,
        )
        bars = tuple(bar(at, ref) for at in dates[:-1]) + (bar(640, ref, 1000 + index if index else price, volume),)
        return Peer(listing=stock, bars=bars, common_basis=True)

    return Study(
        snapshot=snapshot(650),
        sessions=dates,
        rules=Rules(minimum_peers=5, max_gap_bp=100),
        sector=tuple(series(i) for i in range(5)),
        event_clear=True,
    )


def test_rank_precedes_breakout_and_is_bound_to_the_cut():
    data = study()
    signal = screen(data)
    assert signal.state == "ready" and signal.sector_rank == 1
    assert screen(study(volume=149)).state == "building"
    assert screen(study(price=1003)).state == "building"
    assert screen(data.model_copy(update=dict(sector=data.sector[:-1]))).state == "unavailable"
    peer = data.sector[-1]
    for change in (dict(known_ms=651), dict(committed=101), dict(actions_verified=False)):
        revised = peer.model_copy(update=dict(bars=peer.bars[:-1] + (peer.bars[-1].model_copy(update=change),)))
        assert screen(data.model_copy(update=dict(sector=data.sector[:-1] + (revised,)))).state == "unavailable"
    with pytest.raises(ValueError):
        screen(data.model_copy(update=dict(snapshot=snapshot(650, horizon="intraday"))))


def test_delivery_is_a_separate_challenger():
    data = study()
    check = Delivery(issuer="issuer", close_ms=640, known_ms=650, committed=100, confirmed=True)
    for stamp, expected in ((650, True), (651, None)):
        seen = screen(data.model_copy(update=dict(confirmation=check.model_copy(update=dict(known_ms=stamp)))))
        assert seen.state == "ready" and seen.delivery_challenger is expected


def test_entry_gap_costs_exit_and_complete_blocks():
    data = study()
    signal = screen(data)
    calendar = tuple(range(700, 2700, 100))
    rows = tuple(Day(open_ms=t, bar=bar(t + 80, price=1110)) for t in calendar)
    first = Opening(issuer="issuer", open_ms=700, checked_ms=701, ask_paise=1111, event_clear=True, verified_first=True)
    sale = Settlement(issuer="issuer", trigger_ms=2681, observed_ms=2701, bid_paise=1200, fees_paise=3, verified=True)

    def run(path=rows, opening=first, exit_receipt=sale, **kw):
        return evaluate(data, signal, calendar, path, opening, exit_receipt, **kw)

    result = run()
    assert result.complete_block and result.status == "timer" and result.net_paise == 86
    assert run(challenger=True).status == "no-candidate"
    assert run(opening=first.model_copy(update=dict(ask_paise=1112))).status == "gap"
    assert run(opening=first.model_copy(update=dict(event_clear=False))).status == "event"
    assert run(exit_receipt=None).status == "unpriced"
    assert not run(rows[:-1]).complete_block and run(rows[:-1]).net_paise is None
    prior = rows[:1] + (Day(open_ms=800, bar=bar(880, price=950)),)
    assert run(prior).status == "unpriced"
    exit_receipt = sale.model_copy(update=dict(trigger_ms=881, observed_ms=901, bid_paise=900))
    assert run(prior, exit_receipt=exit_receipt).net_paise == -214
    with pytest.raises(ValueError):
        run(rows[1:])
    with pytest.raises(ValueError):
        evaluate(data, signal.model_copy(update=dict(strategy_sha256="0" * 64)), calendar, rows, first, sale)
