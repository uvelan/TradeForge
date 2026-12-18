"""Paper formation tests over synthetic, closed, stream-shaped M1 evidence."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from research_backend.app import paper_baselines as baseline, strategy_definitions as legacy
from research_backend.app.markets import feature_readiness, instrument_registry
from research_backend.app.markets.contracts import digest

M = 60_000
START = 1_770_094_800_000
GAP = [(110000, 110010, 109990, 110005), (110005, 110050, 110000, 110045), (110045, 110060, 110020, 110055)]
TREND = [10000, 10100, 10100, 10100, 10100, 10100, 10200]


def item(symbol="EURUSD", venue="FX"):
    return dict(identity=digest([venue, symbol]), symbol=symbol, venue=venue, tick_size=1 if venue == "FX" else 5)


def snapshot(entry, prices):
    source = "d"*64
    end = START + len(prices)*M
    stamp = end+3000
    bars = []
    for i, values in enumerate(prices):
        if type(values) is int:
            values = (values,)*4
        bid = dict(zip(("open", "high", "low", "close"), values, strict=True))
        bars.append(dict(start_ms=START+i*M, end_ms=START+(i+1)*M, bid=bid,
                         ask={k: v+10 for k, v in bid.items()}, count=4, closed=True, source_id=source, gap=False))
    point = dict(**entry, seq=50, quote_seq=50, bars=bars, gaps=[], source_id=source,
                 expected_source_id=source, session_start_ms=START, active=True, status="OPEN", cursor=stamp,
                 published_ms=stamp, received_ms=end+2000, observed_ms=end+1000, bid=112000, ask=112010)
    result = feature_readiness.evaluate(point, [], at_ms=stamp, frame="M1", lookback=baseline.lookback(entry))
    assert result["ready"]
    return result


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"])
def test_single_primary_schema_two_each_way_without_expanding_legacy(symbol):
    instrument = item(symbol)
    config = baseline.definition(instrument)
    assert config["schema_version"] == 2 and config["directions"] == ["BUY", "SELL"]
    assert config["lookback"] == 3 and config["price_basis"] == "BID"
    raw = config["rule"]["strategy"]
    model = baseline._GapSignal.model_validate(raw)
    assert isinstance(model, legacy.StrategyDefinitionV2)
    assert model.instruments.primary.symbol == symbol and model.instruments.comparison is None
    assert model.trigger.children[0].observation == "FVG_STATE"
    if symbol in {"EURUSD", "GBPUSD"}:
        assert legacy.validate_definition(raw)["valid"]
    else:
        with pytest.raises(ValidationError):
            legacy.StrategyDefinitionV2.model_validate(raw)
    assert baseline.signal(instrument, snapshot(instrument, GAP)) == "BUY"
    assert baseline.signal(instrument, snapshot(instrument, GAP[::-1])) == "SELL"
    # Change only the third low to touch, rather than clear, the first high.
    touching = [*GAP[:2], (110045, 110060, 110010, 110055)]
    assert baseline.signal(instrument, snapshot(instrument, touching)) is None
    assert baseline.signal(instrument, snapshot(instrument, touching[::-1])) is None


@pytest.mark.parametrize("venue", ["NSE", "BSE"])
def test_long_only_cash_uses_exact_prior_means_and_separate_new_close(venue):
    instrument = item("SYNTH", venue)
    config = baseline.definition(instrument)
    assert config["schema_version"] == config["version"] == 1
    assert config["lookback"] == 7 and config["directions"] == ["BUY"]
    # A trade volume model would be invalid on these quote bars.
    assert baseline.signal(instrument, snapshot(instrument, TREND)) == "BUY"
    for prices in [TREND[::-1], [10100]*6 + [10200], [10000]+[10100]*6, [10200]+[10100]*5+[10000]]:
        assert baseline.signal(instrument, snapshot(instrument, prices)) is None
    # One tick of difference, even where rounding the averages would tie.
    assert baseline.signal(instrument, snapshot(instrument, [10095]+[10100]*5+[10105])) == "BUY"


@pytest.mark.parametrize("instrument,prices", [(item(), GAP), (item("SYNTH", "NSE"), TREND)])
def test_exact_closed_cutoff_only(instrument, prices):
    original = snapshot(instrument, prices)
    assert baseline.signal(instrument, None) is None
    for changes in [dict(frame="M5"), dict(ready=False), dict(reasons=["MISSING_BAR"]),
                    dict(peers=[{}]), dict(order_authority=True), dict(bars=original["bars"][:-1]),
                    dict(at_ms=original["at_ms"]+M), dict(at_ms=original["at_ms"]-1001),
                    dict(lookback=original["lookback"]+1), dict(bars=original["bars"]+[original["bars"][-1]])]:
        assert baseline.signal(instrument, original | changes) is None
    for changes in [dict(identity="b"*64), dict(symbol="GBPUSD"), dict(venue="BSE"),
                    dict(ready=False), dict(active=False), dict(source_ok=False), dict(status="CLOSED"),
                    dict(reasons=["OFF_SOURCE"]), dict(age_ms=10001), dict(receipt_lag_ms=10050)]:
        assert baseline.signal(instrument, dict(original, primary=original["primary"] | changes)) is None
    for changes in [dict(closed=False), dict(gap=True), dict(start_ms=START+1), dict(end_ms=START+M+1),
                    dict(count=0), dict(ask={}), dict(bid={})]:
        edited = deepcopy(original)
        edited["bars"][0].update(changes)
        assert baseline.signal(instrument, edited) is None
    for value in [True, 10.2, 0, 10**12+1]:
        edited = deepcopy(original)
        edited["bars"][0]["bid"]["high"] = value
        assert baseline.signal(instrument, edited) is None
    crossed = deepcopy(original)
    crossed["bars"][0]["ask"] = {k: v-10 for k, v in crossed["bars"][0]["bid"].items()}
    assert baseline.signal(instrument, crossed) is None
    for tick in [None, 0, 13]:
        assert baseline.signal(dict(instrument, tick_size=tick), original) is None
    # Quote counts, late flags and post-correction provenance are not trend values.
    for bar in original["bars"]:
        bar.update(count=900, late=True, revised=True)
    before = deepcopy(original)
    assert baseline.signal(instrument, original) == "BUY"
    assert original == before


def test_registry_scope_fail_closed_and_stable_replay_contracts():
    assert tuple(instrument_registry.BASELINE) == baseline._FX
    for unsupported in [item("USDJPY"), item("SYNTH", "OTHER"), item("", "NSE")]:
        with pytest.raises(ValueError):
            baseline.definition(unsupported)
        assert baseline.signal(unsupported, snapshot(item(), GAP)) is None
    pins = {}
    for instrument in [item(x) for x in instrument_registry.BASELINE] + [item("SYNTH", v) for v in ("NSE", "BSE")]:
        config = baseline.definition(instrument)
        pins[instrument["venue"] + "." + instrument["symbol"]] = digest(config)
        config["rule"].clear()
        assert baseline.definition(instrument)["rule"]
    assert pins == {
        "BSE.SYNTH": "cf4d419db5cd398c908a2c422c2ed71447ea60291b6bae06c951bbfc1218c9f8",
        "FX.AUDUSD": "24bac02f2d2dcc8b1e553c6c98e8b154344756d162dbeafed25c1fbc3214720e",
        "FX.EURUSD": "f3038658cb967ebc9f761e32246166963a1dd500db8e111a23eeac792509b28f",
        "FX.GBPUSD": "1415bb704dfc6fb70e7d2e5b54f6e2d40b41b5b132de001634a5c7a4c39a36a6",
        "FX.NZDUSD": "e6a2fe171445ea0068b9f07cf84f9587a6b2f0a09ba7f57b0f87f5c1e13d437f",
        "NSE.SYNTH": "fad627667beb082c4baf9175d2722a4eeca015b1ee3243135f30b8095171089e",
    }
