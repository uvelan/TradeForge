from datetime import date, datetime

import pytest

from research_backend.app.contracts_v2 import Epochs, Scope, Snapshot
from research_backend.app.fx_news.identity import Event, Fact, Source, history, surprise, validate


def snapshot(pair="EURUSD", position=20, cutoff=100):
    return Snapshot(
        scope=Scope(venue="FX", subject=pair, horizon="session", cutoff_ms=cutoff),
        id="cut",
        profile="forex",
        principal="user",
        position=position,
        epochs=Epochs(**dict.fromkeys(Epochs.model_fields, 1)),
        expires_ms=200,
    )


def source(channel="official", currency="USD"):
    return Source(
        id=currency + channel,
        currency=currency,
        channel=channel,
        zone="America/New_York",
        holidays=(date(2026, 1, 1),),
        from_ms=0,
        until_ms=300,
    )


def fact(kind="actual", pos=3, ms=30, currency="USD", **updates):
    channel = {"forecast": "consensus", "schedule": "calendar", "wire": "wire"}.get(kind, "official")
    defaults = dict(
        source=currency + channel,
        item=kind,
        version="v1",
        previous=None,
        status="original",
        event=Event(currency=currency, series="CPI", period="Jan", unit="bp"),
        kind=kind,
        value=12,
        citation="ref",
        published_ms=ms,
        received_ms=ms,
        processed_ms=ms,
        mapped_ms=ms,
        embargo_ms=0,
        committed_by_ms=ms,
        precision_ms=1,
        uncertainty_ms=0,
        clock_domain="UTC",
        receipt_position=pos,
        processing_position=pos,
        committed=pos,
    )
    return Fact(**(defaults | updates))


def test_local_calendar_dst_holiday_and_role():
    cal = source("calendar")
    assert cal.scheduled_ms(datetime(2026, 3, 9, 8)) - cal.scheduled_ms(datetime(2026, 3, 6, 8)) == 71 * 3600000
    for invalid in (datetime(2026, 3, 8, 2), datetime(2026, 11, 1, 1), datetime(2026, 1, 1)):
        with pytest.raises(ValueError):
            cal.scheduled_ms(invalid)
    validate(cal, fact("schedule"))
    with pytest.raises(ValueError):
        validate(cal, fact())
    with pytest.raises(ValueError):
        validate(source("official", "EUR"), fact())


@pytest.mark.parametrize("pair", ["EURUSD", "USDEUR"])
def test_revision_graph_ignores_arrival_order(pair):
    cut = snapshot(pair)
    v1 = fact()
    v2 = fact(pos=2, value=13, version="v2", previous="v1", status="amended")
    assert history((v2,), cut).state == "conflict"
    assert history((v2, v1, v2), cut).chain == (v1, v2)
    assert history((v1, v2, v2.model_copy(update={"version": "branch"})), cut).state == "conflict"
    assert (
        history((v1, v2.model_copy(update={"event": v1.event.model_copy(update={"period": "Feb"})})), cut).state
        == "conflict"
    )
    gone = v2.model_copy(update={"status": "retracted", "value": None})
    assert history((gone,), cut).state == history((gone, v1), cut).state == "withdrawn"
    added = fact(pos=4, status="reinstated", previous="v2", version="v3")
    assert history((gone, v1, added), cut).chain[-1] == added
    assert history((gone, v1, added.model_copy(update={"status": "amended"})), cut).state == "withdrawn"


@pytest.mark.parametrize(
    "late",
    [
        {"precision_ms": 11},
        {"uncertainty_ms": 10},
        {"committed_by_ms": 31},
        {"embargo_ms": 30},
        {"committed": 4},
        {"published_ms": 30},
    ],
)
def test_no_retrospective_surprise_or_uncommitted_data(late):
    cut = snapshot()
    actual = history((fact(ms=40, published_ms=30),), cut)
    forecast = fact("forecast", 1, 20, value=9)
    assert surprise(history((forecast,), cut), actual) == 3
    assert surprise(history((forecast.model_copy(update=late),), cut), actual) is None
    assert not history((forecast,), snapshot(position=0)).chain
    assert not history((forecast,), snapshot(cutoff=19)).chain
