"""Small synthetic paper archive. Two different parents share one close."""

import csv
import io
import json
from hashlib import sha256

import pytest

from research_backend.app.replay.coverage import LEGACY_NAMES, verify
from research_backend.app.replay.coverage._bundle import ARMS, BOOKS, COLUMNS, REGISTRY, ROLE_COLUMNS


def _csv(columns, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def _json(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode()


def _bundle(change=None):
    sources = {"launch.json": {}, "deadline.json": {}}
    tables = {name: [] for name in COLUMNS}
    roles = []
    for family, arms in ARMS.items():
        books = {arm: {"events": []} for arm in arms}
        reviews = {}
        sources[family] = dict(config={}, diagnostic_only=True, order_authority=False, books=books, reviews=reviews)
        for pair in ("BBB", "AAA"):
            facts = dict(symbol=pair, side="BUY", close_ms=0, quote_ms=int(family == "V3" and pair == "BBB"))
            vote = dict(finished_ms=50, verdict="PASS", reason="OK")
            reviews[pair] = dict(facts=facts, seq=1, at=1, context=dict(changes=[]), ml=vote, gemma=vote, bonsai=vote)
        for arm in arms:
            book = f"{family} {arm}"
            roles.append(
                dict(
                    source_family=family,
                    legacy_id=arm,
                    role_key=f"role_{arm.lower()}",
                    display_name=f"Role {arm}",
                    proposed_use="reference",
                )
            )
            counts = dict.fromkeys(COLUMNS["agents.csv"], 0)
            gate = "control" if arm == "A" else "pass" if arm <= "F" else "missing"
            reason = {"control": "no reviewer", "pass": "all required votes positive", "missing": "not recorded"}[gate]
            counts["passes" if gate == "pass" else gate] = 2
            counts.update(
                book=book,
                role=LEGACY_NAMES[ord(arm) - 65],
                parents=2,
                worst_trade_cents="",
                median_completion_s=0.05 if gate == "pass" else "",
            )
            tables["agents.csv"].append(counts)
            for index, pair in enumerate(("AAA", "BBB"), 1):
                label = f"P{index:02d}"
                base = dict(parent=label, pair=pair, side="BUY")
                if book == "Original A":
                    outcomes = dict.fromkeys(BOOKS, "none")
                    if index == 1:
                        outcomes["Original A"] = "RISK_INCREASE"
                        counts.update(reservations=1, risk_rejects=1, peak_holds=1)
                        tables["reservations.csv"].append(
                            dict(
                                **base,
                                book=book,
                                setup_ist="05:30",
                                link="inferred",
                                risk_cents=2,
                                outcome="RISK_INCREASE",
                                reserved_ist="05:30:00.009",
                                posted_ist="05:30:00.099",
                            )
                        )
                    tables["parents.csv"].append(
                        dict(
                            **base,
                            **outcomes,
                            ist="05:30",
                            seq_equal=True,
                            fields="equal" if index == 1 else "quote_ms",
                            context_moves_equal=True,
                            quote_delta_ms=index - 1,
                            ml="PASS OK",
                            gemma="PASS OK",
                            bonsai="PASS OK",
                            ml_finish_delta_ms=0,
                            gemma_finish_delta_ms=0,
                            bonsai_finish_delta_ms=0,
                        )
                    )
                reserved = index == 1 and book == "Original A"
                tables["decisions.csv"].append(
                    dict(
                        **base,
                        book=book,
                        ist="05:30",
                        review=gate,
                        reason=reason,
                        completion_from_close_ms=50 if gate == "pass" else "",
                        reservation="inferred" if reserved else "none",
                        outcome="RISK_INCREASE" if reserved else "no reservation",
                    )
                )
    if change:
        change(sources, tables, roles)
    native = {name: _json(data) for name, data in sources.items()}
    native.update({"reconciliation.csv": b"family,book\n", "protection/verified-exits.csv": b"family,book\n"})
    exports = {name: _csv(COLUMNS[name], rows) for name, rows in tables.items()}
    manifest = dict(
        source_sha256={k: sha256(v).hexdigest() for k, v in native.items()},
        output_sha256={k: sha256(v).hexdigest() for k, v in exports.items()},
        row_counts={k: len(v) for k, v in tables.items()},
    )
    return {**native, **exports, "manifest.json": _json(manifest), REGISTRY: _csv(ROLE_COLUMNS, roles)}


def test_distinct_same_clock_unknown_delivery_and_binding():
    raw = _bundle()
    result = verify(raw)
    assert verify(dict(reversed(raw.items()))) == result
    assert result["totals"] == dict(
        parents=2,
        closes=1,
        roles=18,
        decisions=36,
        matching_facts_sequence=1,
        reservations=1,
        unknown_delivery=32,
        missing=12,
        shared_baseline=0,
    )
    assert result["flags"] == dict(asymmetric_baseline=["P01"], facts_or_sequence=["P02"], context_moves=[])
    assert result["parents"][0]["missing"] == [f"V3 {arm}" for arm in "GHIJKL"]
    assert result["roles"][0]["role_key"] == "role_a"
    assert result["decisions"][2]["review"] == "pass"
    for decision in result["decisions"]:
        assert decision["hypothetical_return"] is None
        assert decision["delivery"] == ("not_required" if decision["review"] == "control" else "unknown")
    assert result.pop("digest") == sha256(_json(result)).hexdigest()


@pytest.mark.parametrize(
    "name",
    ["Original", "V3", "launch.json", "deadline.json", "reconciliation.csv", "protection/verified-exits.csv", *COLUMNS],
)
def test_hash_mismatch(name):
    raw = _bundle()
    raw[name] += b" "
    with pytest.raises(ValueError, match="hash"):
        verify(raw)


@pytest.mark.parametrize(
    "change",
    [
        lambda s, t, r: r.pop(),
        lambda s, t, r: r.append(r[0]),
        lambda s, t, r: r[0].update(role_key="other"),
        lambda s, t, r: t["agents.csv"][0].update(parents=1),
        lambda s, t, r: t["parents.csv"][1].update(fields="equal"),
        lambda s, t, r: t["decisions.csv"].pop(),
        lambda s, t, r: t["decisions.csv"][0].update(parent="P02"),
        lambda s, t, r: t["decisions.csv"][1].update(net_cents=0),
        lambda s, t, r: t["decisions.csv"][2].update(completion_from_close_ms=1),
        lambda s, t, r: t["reservations.csv"][0].update(link="direct"),
        lambda s, t, r: s["V3"]["reviews"]["AAA"].update(G=dict(finished_ms=30, reason="OK", verdict="PASS")),
        lambda s, t, r: s["V3"]["reviews"]["AAA"]["ml"].update(finished_ms=0),
        lambda s, t, r: s["V3"]["reviews"]["BBB"]["facts"].update(symbol="AAA"),
        lambda s, t, r: s["V3"].update(order_authority=True),
    ],
)
def test_rehashed_inconsistent_evidence(change):
    with pytest.raises(ValueError):
        verify(_bundle(change))
