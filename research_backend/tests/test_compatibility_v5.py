"""The coupled replay remains on the single incumbent compatibility owner."""

from datetime import date

import pytest
from fastapi import HTTPException

from research_backend.app import agent_entries, agent_model, agents


@pytest.mark.parametrize("fault,expected", [("missing", 0), ("truncated", 0), ("limit", 20), ("failed", 7)])
def test_all_preflight_and_single_call_counter(monkeypatch, fault, expected):
    rows = [{"venue": "NSE" if i < 11 else "FX", "id": i} for i in range(21)]
    calls = []
    saved = []
    run = agents.ModelRun(day=date(2025, 1, 10), provider="ollama", scope="ALL")
    monkeypatch.setattr(agents.agent_replay, "replay", lambda *a: dict(sessions=rows, truncated=fault == "truncated"))
    monkeypatch.setattr(agents.history, "read", lambda key: rows[key])

    def prepare(session, row, settings, agreement, variants):
        row["model"] = dict(available=not (fault == "missing" and row["id"] == 20))
        variants["model"][row["venue"] == "FX", "test"][0].append(session)

    def resolve(batches, settings, *, decide, **kwargs):
        for session in batches[0]:
            decide(session, 0, 1, "proof", {}, 1)

    def infer(client, provider, model, facts, **kwargs):
        calls.append(facts["id"])
        if fault == "failed" and len(calls) == 7:
            raise HTTPException(502)
        return dict(action="SKIP", reason="offline")

    monkeypatch.setattr(agent_entries, "_prepare", prepare)
    monkeypatch.setattr(agent_entries, "_resolve", resolve)
    monkeypatch.setattr(agent_model, "infer", infer)
    monkeypatch.setattr(agent_model, "evidence", lambda s, *a: (dict(id=s["id"]), {}))
    monkeypatch.setattr(agent_model, "_name", lambda *a: "offline")
    monkeypatch.setattr(agent_model, "save", lambda *a: saved.append(a))
    with pytest.raises(HTTPException) as err:
        agents.model_replay(run)
    assert err.value.status_code == (502 if fault == "failed" else 409)
    assert calls == list(range(expected)) and saved == []
    assert not agent_model.RUNNING.locked()


def test_one_compatibility_owner_and_fresh_consent():
    run = agents.ModelRun(day=date(2025, 1, 10), provider="openai", scope="ALL", cloud_consent=True)
    with agent_model.RUNNING, pytest.raises(HTTPException) as concurrent:
        agents.model_replay(run)
    assert concurrent.value.status_code == 409
    with pytest.raises(HTTPException) as refused:
        agents.model_replay(agents.ModelRun(day=run.day, provider=run.provider, scope=run.scope))
    assert refused.value.status_code == 403


def test_coupled_receipts_are_checked_as_a_whole():
    from research_backend.app.compatibility import Cut, Pool, verify
    from research_backend.app.policy_bounds import Boundary, Slice

    def pool(name, after):
        held = (name + "1",)
        pending = () if after else (name + "2",)
        part = Slice(
            owner="legacy",
            outstanding=tuple((i, 1) for i in held + pending),
            uncommitted=int(after),
            priced=True,
            frozen=False,
            unlock_ms=100,
        )
        limit = Boundary(
            budget=name, unit="cents" if name == "FX" else "paise", maximum=2, consumed=0, reset_ms=99, slices=(part,)
        )
        return Pool(
            name=name,
            owner="legacy",
            held=held,
            pending=pending,
            emergency=held if after else (),
            retests=pending,
            limit=limit,
        )

    before = Cut(
        transaction="old",
        revision=1,
        generation=2,
        committed=True,
        pools=tuple(pool(m, False) for m in ("FX", "India")),
    )
    a, b = pool("FX", True), pool("India", True)
    after = Cut(transaction="new", revision=2, generation=2, committed=True, pools=(a, b))
    verify(before, after, "EMERGENCY")
    for change in (
        dict(generation=1),
        dict(committed=False),
        dict(pools=(a,)),
        dict(pools=(a, a)),
        dict(pools=(a, b.model_copy(update={"emergency": ()}))),
        dict(pools=(a, before.pools[1])),
        dict(pools=(a, b.model_copy(update={"limit": b.limit.model_copy(update={"maximum": 3})}))),
    ):
        with pytest.raises(ValueError):
            verify(before, after.model_copy(update=change), "EMERGENCY")
