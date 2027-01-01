import pytest
from test_paper_runtime import change, desk, paper_ledger, prepare, refresh, runtime
from test_paper_runtime import isolated as isolated


@pytest.mark.parametrize("action", ["PAUSE", "EMERGENCY"])
def test_control_rolls_back_both_pools_on_interruption(monkeypatch, action):
    s = prepare(monkeypatch, ("AUDUSD", "NZDUSD", "NSE", "BSE"))
    refresh(s)
    s.tick({"AUDUSD": s.prices["AUDUSD"]})
    assert any(r["quantity"] for r in refresh(s))

    def state():
        return runtime.snapshot("TEST")["revision"], paper_ledger.audit(desk.FX), paper_ledger.audit(desk.CASH)

    initial = state()
    assert initial[1]["pending"] and initial[2]["pending"]
    original = runtime._book
    calls = []

    def unavailable(conn, name, data):
        calls.append(name)
        if len(calls) > 1:
            raise TimeoutError
        return original(conn, name, data)

    with monkeypatch.context() as m:
        m.setattr(runtime, "_book", unavailable)
        with pytest.raises(TimeoutError):
            change(action)
    assert state() == initial
    change(action)
    _, fx, cash = state()
    assert not fx["pending"] and not cash["pending"]
