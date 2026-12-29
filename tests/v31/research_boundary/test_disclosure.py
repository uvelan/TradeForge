"""A registered, redacted prompt is usable only through permitted ancestry and budget."""
from datetime import UTC, datetime

import pytest

from research_backend.app.replay.meter import Gateway, MeterError, Policy, Prompt, Rate, Request, Usage
from research_backend.app.replay.qualification import Artifact, Lineage


def test_lineage_and_budget_both_apply_to_the_exact_prompt(tmp_path):
    now = int(datetime(2026, 1, 31, 23, 59, 59, tzinfo=UTC).timestamp() * 1000)
    rate = Rate(5_000_000_000, 10_000_000_000, now - 60000, now + 3600000)
    lineage = Lineage()
    lineage.add(Artifact("clean", "snapshot", disclose=True))
    lineage.add(Artifact("held", "label", sealed=True))
    lineage.add(Artifact("derived", "summary", parents=("held",), disclose=True))
    lineage.add(Artifact("prior", "snapshot", disclose=True))
    lineage.add(Artifact("journal", "journal", parents=("prior",), disclose=True))
    prompt = Prompt("audit", "delay", 1)
    lineage.register_prompt(("clean",), prompt.encode())
    lineage.register_prompt(("journal",), prompt.encode())
    lineage.correct("prior")
    with pytest.raises(ValueError):
        lineage.register_prompt(("derived",), prompt.encode())
    meter = Gateway(tmp_path / "budget.db", clock=lambda: now, authorize_prompt=lineage.authorize_prompt,
                    policy=lambda: Policy(True, True, True, True), rate=lambda _: rate)
    meter.initialize()
    for source in ("held", "derived", "unknown", "journal"):
        with pytest.raises(MeterError):
            meter.submit(Request("attempt-" + source, (source,), prompt))
    with pytest.raises(MeterError):
        meter.submit(Request("edited", ("clean",), Prompt("audit", "delay", 2)))
    assert meter.snapshot().reserved == 0
    assert meter.submit(Request("trial-one", ("clean",), prompt)).ceiling == 45_000_000
    # A lost acknowledgement remains an obligation across the UTC month boundary.
    now += 2000
    meter.reconcile(0)
    with pytest.raises(MeterError, match="duplicate"):
        meter.submit(Request("repeated", ("clean",), prompt))
    second, third = (Prompt("audit", "delay", n) for n in (3, 4))
    for item in (second, third):
        lineage.register_prompt(("clean",), item.encode())
    meter.submit(Request("trial-two", ("clean",), second))
    assert meter.snapshot().reserved == 90_000_000
    with pytest.raises(MeterError, match="work limit"):
        meter.submit(Request("trial-three", ("clean",), third))
    usage = Usage(6000, 1000, 500, 45_000_000, "investigate")
    meter.settle("trial-two", usage)
    before = meter.snapshot()
    meter.settle("trial-two", usage)
    assert meter.snapshot() == before
    assert before.spent == before.reserved == 45_000_000


def test_correction_while_pricing_cannot_admit_a_previously_authorized_summary(tmp_path):
    lineage = Lineage()
    lineage.add(Artifact("settlement", "snapshot", disclose=True))
    lineage.add(Artifact("summary", "summary", parents=("settlement",), disclose=True))
    prompt = Prompt("audit", "settlement", 1)
    lineage.register_prompt(("summary",), prompt.encode())
    now = 1_700_000_000_000

    def price(_):
        lineage.correct("settlement")
        return Rate(5_000_000_000, 10_000_000_000, now - 100, now + 3600000)

    meter = Gateway(tmp_path / "meter.db", clock=lambda: now, authorize_prompt=lineage.authorize_prompt,
                    policy=lambda: Policy(True, True, True, True), rate=price)
    meter.initialize()
    with pytest.raises(MeterError):
        meter.submit(Request("trial-corrected", ("summary",), prompt))
    assert meter.snapshot().reserved == 0
