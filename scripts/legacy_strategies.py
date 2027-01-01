"""Replay the public strategy evaluator and historical prefix fixtures with no supervisor."""

import json
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

BASE = 1577959200
DATA = Path(__file__).resolve().parents[1] / "docs/legacy-strategy-inputs.json"


def series(symbol, frame, bars):
    from research_backend.app.storage import write_partition

    step = 60 if frame == "M1" else 300
    rows = [
        dict(time=BASE + i * step, open=o, high=h, low=low, close=c, volume=0, closed=True)
        for i, (o, h, low, c) in enumerate(bars)
    ]
    feed = "isolated-evaluator-fixture"
    part = write_partition("DUKASCOPY", feed, symbol, "candles", frame, "BID", rows)
    return dict(
        source="DUKASCOPY_SAVED",
        feed_id=feed,
        symbol=symbol,
        timeframe=frame,
        price_basis="BID",
        calendar={"kind": "continuous"},
        partitions=[{"id": part["id"], "sha256": part["sha256"]}],
    )


def selections(inputs):
    from research_backend.app.strategy_evidence import fingerprint

    first = [(104, 105, 103.5, 104.5)] * 12
    first[3] = (104.5, 106, 103.5, 104.5)
    second = [
        (104, 105, 102.75, 104.5),
        (104.75, 105, 104, 104.8),
        (104, 104.5, 103.5, 104),
        (103.5, 104, 102, 103.5),
        (104, 104.5, 103.5, 104),
        (104, 104.5, 103.5, 104),
    ]
    records = [
        series("EURUSD", "M5", [(103, 105, 100, 103)] * 12 + first + second),
        series("GBPUSD", "M5", [(113, 115, 111, 113)] * 30),
    ]
    for symbol, sequence, normal in (("EURUSD", inputs["left"], 11), ("GBPUSD", inputs["right"], 24)):
        values = [normal] * 80 + sequence + [normal] * (70 - len(sequence))
        records.append(series(symbol, "M1", [(v, v + 1, v - 1, v) for v in values]))
    bars = [(99, 100, 97, 99)] * 8 + [
        (100, 108, 100, 108),
        (106, 110, 105, 109),
        (105, 108, 102, 104),
        (103, 105, 101, 103),
        (105, 112, 104, 110),
        (111, 115, 110, 113),
        (113, 119, 113, 118),
        (121, 124, 120, 123),
        (123, 126, 120, 125),
        (124, 126, 121, 125),
        (124, 126, 121, 125),
    ]
    current = dict(id="ISOLATED_CANONICAL_FIXTURE", series=records, start=BASE, end=BASE + 9000)
    history = dict(
        id="INTEGRITY_FIXTURE", series=[series("EURUSD", "M5", bars)], start=BASE, end=BASE + len(bars) * 300
    )
    return [dict(row, fingerprint=fingerprint(row)) for row in (current, history)]


async def exercise(check, stamp):
    from research_backend.app import historical_strategy_engine as engine
    from research_backend.app import historical_strategy_inputs as inputs
    from research_backend.app import historical_strategy_store as store
    from research_backend.app import storage, strategy_routes
    from research_backend.app import strategy_evaluation_routes as routes
    from research_backend.app import strategy_evaluation_sources as sources
    from research_backend.app.strategy_definitions import StrategyDefinitionV2

    data = json.loads(DATA.read_bytes())
    with patch.object(storage, "utc_now", return_value=stamp):
        records = selections(data)
    with (
        patch.object(inputs, "selection_catalog", return_value=records),
        patch.object(sources, "selection_catalog", return_value=records),
        patch.object(routes, "selection_catalog", return_value=records),
        patch.object(store, "utc_now", return_value=stamp),
        patch.object(store, "time", return_value=1767325800),
        patch.object(routes, "utc_now", return_value=stamp),
        patch.object(strategy_routes, "utc_now", return_value=stamp),
        patch.object(strategy_routes, "uuid4", side_effect=[UUID(int=i) for i in range(31, 41)]),
    ):
        for name, selection in zip(("evaluation", "history"), records, strict=True):
            version = await check("strategies/v1", body=data[name], status=201, label=name)
            body = dict(
                evaluator_version=6,
                purpose="HISTORICAL_SIMULATION",
                strategy_id=version["strategy_id"],
                strategy_version_id=version["version_id"],
                configuration_fingerprint=version["configuration_fingerprint"],
                selection_id=selection["id"],
                selection_fingerprint=selection["fingerprint"],
                warmup_start=BASE,
            )
            if name == "evaluation":
                body.update(evaluation_start=BASE + 3900, cutoff=BASE + 7800)
                api = "strategy-evaluations/v1"
                await check(api + "/validate", body=body)
                initial = await check(api, body=body, status=201)
                scope = {"run_id": initial["run_id"]}
                path = api + "/{run_id}"
                advanced = await check(
                    path + "/advance",
                    values=scope,
                    body={"cutoff": BASE + 8400, "expected_decision_id": initial["decision"]["decision_id"]},
                )
                if advanced["state"] != "TRIGGER_QUALIFIED":
                    raise AssertionError("Unexpected synthetic evaluation")
                await check(path, values=scope)
                await check(path + "/reconstruct", values=scope, body={"cutoff": advanced["cutoff"]})
                await check(path + "/decisions", values=scope)
                await check(path + "/attempts/{attempt_id}", values={**scope, "attempt_id": advanced["attempt_id"]})
                cutoff = advanced["cutoff"]
                exact = next(r["evidence_reference"] for r in advanced["rules"] if r["id"] == "expand")
                event = exact["calculation_snapshot"], exact["event_id"]
            else:
                body.update(
                    evaluation_start=BASE + 1800,
                    cutoff=selection["end"],
                    rearm="NEW_CONTEXT_FAMILY",
                    max_attempts=6,
                    context_alias="bound_gap",
                )
                api = "historical-strategy-runs/v1"
                await check(api + "/partitions", query="?feed_id=isolated-evaluator-fixture&symbol=EURUSD")
                await check(api + "/validate", body=body)
                created = await check(api, body=body, status=202)
                identifier = created["run_id"]
                path = api + "/{run_id}"
                scope = {"run_id": identifier}
                await check(path + "/cancel", values=scope, body={})
                await check(path + "/resume", values=scope, body={})
                # Drive the pure prefix calculation synchronously. Never start the worker.
                run = inputs.prepare_historical(inputs.HistoricalInput.model_validate(body))
                model = StrategyDefinitionV2.model_validate(run["definition"])
                evidence = inputs.verified_evidence(model, run)
                if store.claim("fixture") != identifier:
                    raise AssertionError("Unclaimed fixture")
                engine.run_chunks(
                    run,
                    evidence,
                    model,
                    lambda *args, key=identifier: store.publish(key, "fixture", *args),
                    chunk_size=2,
                )
                for suffix in (
                    "",
                    "/attempts",
                    "/intents",
                    "/opportunities",
                    "/checkpoint",
                    "/recorded-sessions",
                    "/recorded-replay",
                ):
                    await check(path + suffix, values=scope)
                rows = await check(path + "/decisions", values=scope)
                cutoff = rows[0]["cutoff"]
                event = None
            target = path + "/decisions/{cutoff}"
            scope["cutoff"] = cutoff
            decision = await check(target, values=scope)
            if event is None:
                event = next(iter(decision["supporting_events"])).split(":", 1)
            scope.update(snapshot=event[0], event_id=event[1])
            for suffix in ("", "/chart"):
                await check(target + "/evidence/{snapshot}/{event_id}" + suffix, values=scope)
