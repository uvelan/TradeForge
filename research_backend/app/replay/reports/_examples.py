"""Explicitly fabricated examples for operator-interface rehearsals only."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256

from .status import Health, Pool, Research, Surveillance

PARENTS = ("P14", "P15", "P34", "P37", "P38", "P63", "P75")
VIEWS = {"A": "Gap Retest", "E": "Trend Alignment", "F": "Setup Quality", "J": "Exposure Guard"}
NAMES = {**VIEWS, "B": "ML Screening", "C": "ML and Trend Review", "D": "ML and Dual Review",
         "G": "Debate Review", "H": "Quant Screening", "I": "Timed Consensus", "K": "Regime Routing",
         "L": "Weighted Consensus"}
KEYS = tuple((family, arm) for family in ("Original", "V3") for arm in VIEWS if family == "V3" or arm != "J")


def _sample(parent: str, family: str, arm: str) -> dict:
    selected = {
        ("P14", "A"): ("stop", -90), ("P15", "E"): ("stop", -95),
        ("P37", "E"): ("recovery", -210),
        ("P63", "J"): ("RISK_INCREASE", None), ("P75", "A"): ("stop", -110),
    }
    outcome, net = selected.get((parent, arm), ("none", None)) if family == "V3" else ("none", None)
    vote = "control" if arm == "A" else "skip" if (parent, arm) == ("P14", "F") else "pass"
    finish = {"A": None, "E": 8200, "F": 14700, "J": 20}[arm]
    visible = finish + 200 if finish and parent != "P15" else None
    hint = {("P34", "J"): "STALE", ("P38", "F"): "PAUSED"}.get((parent, arm)) if family == "V3" else None
    return dict(family=family, legacy_id=arm, name=VIEWS[arm], run="demo-1", policy=f"demo-{arm}", event_hint=hint,
                model={"E": "review-1", "F": "review-2"}.get(arm),
                receipt=sha256(f"{family}/{arm}/{parent}".encode()).hexdigest(), scope="FX paper", vote=vote,
                finish_ms=finish, delivery="not_required" if vote == "control" else "visible" if visible else "unknown",
                visible_ms=visible, link="none" if outcome == "none" else "direct", outcome=outcome, net_cents=net)


@dataclass(frozen=True)
class Balance:
    at_ms: int
    open: int
    pending: int
    unsettled: int
    closed: int
    recovered: int
    digest: str

    def recover(self, at_ms: int, receipt: str) -> "Balance":
        if at_ms <= self.at_ms or not self.open or not receipt:
            raise ValueError("invalid late settlement")
        pin = sha256(f"{self.digest}/{at_ms}/{receipt}".encode()).hexdigest()
        return replace(self, at_ms=at_ms, open=self.open-1, closed=self.closed+1, recovered=self.recovered+1, digest=pin)


def synthetic() -> dict:
    """Deliberately separate from project(). These values are never defaults for archived evidence."""
    now = 1_700_000_000_000
    snapshot = Surveillance(
        now,
        (Pool("Original", 0, 0, 0, 0, None, 3, now-3000, "active", 45_000, 1200, "blocked", "protection_only"),
         Pool("V3", 2, 1, 1, 0, 12_000, 7, now-9000, "expired", 0, None, "blocked", "unpriced")),
        Health(200, 900, 1400, 6000, 8000, 212, 7, False, 2, True, now-8000, 1100),
        Research(9, 22, "sealed", 3900, 8200, 85_000_000, "inconclusive", False),
    )
    examples: list[dict] = [dict(parent=p, close_ms=now-(12-i)*60_000, facts_equal=p != "P75", seq_equal=p != "P75",
                     rows=[_sample(p, f, a) for f, a in KEYS]) for i, p in enumerate(PARENTS)]
    deadline = Balance(now-30_000, 3, 1, 0, 3, 0, sha256(b"synthetic deadline").hexdigest())
    receipt, = (r["receipt"] for e in examples for r in e["rows"] if r["outcome"] == "recovery")
    settlement = deadline.recover(now-15_000, receipt)
    windows = []
    for family, arms in (("Original", "ABCDEF"), ("V3", "ABCDEFGHIJKL")):
        rows = [r for example in examples for r in example["rows"] if r["family"] == family]
        books = [dict(name=NAMES[arm], net_cents=sum(r["net_cents"] for r in rows
                      if r["legacy_id"] == arm and r["net_cents"] is not None)) for arm in arms]
        windows.append(dict(family=family, start_ms=now-900_000, stop_ms=now-15_000, slots=885,
                            service_missing=2, feed_missing=7, closures=1, books=books,
                            closed=sum(r["net_cents"] is not None for r in rows)))
    return dict(version=1, mode="synthetic", **snapshot.export(), examples=examples, windows=windows,
                coverage=dict(reviewed=7, decisions=49, expected=12, assessed=9), deadline=asdict(deadline),
                settlement=asdict(settlement))
