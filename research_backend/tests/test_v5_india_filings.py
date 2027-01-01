import pytest
from test_v5_india_identity import notice, snapshot
from test_v5_india_read import view

from research_backend.app.india_filings import Document, interpret, paise


def doc(**changes):
    return Document(
        **(
            dict(
                origin="filing",
                item="report",
                version="v1",
                citation="ref",
                kind="filing",
                content_sha256="a" * 64,
                language="mixed",
                period="Q1",
                basis="consolidated",
                metric="value",
                value="₹५००",
                unit="करोड़",
                quality_verified=True,
                signed=False,
                stage="preferred",
                verified_ms=50,
                committed=50,
            )
            | changes
        )
    )


def test_signed_units_and_abstention():
    assert paise("₹५००", "करोड़") == paise("50,000", "lakh") == 500000000000
    assert paise("(1.25)", "लाख") == -12500000
    for bad in ("1O", "1.001", "(-3)", "1,2,3"):
        with pytest.raises(ValueError):
            paise(bad, "INR")
    cut = view((notice(),))

    def assess(*docs):
        return interpret(cut, docs, current=lambda: cut, now_ms=101)

    assert len(assess(doc(), doc(value="2", basis="standalone")).amounts) == 2
    assert assess(doc(), doc(value="-2")).status == "disputed"
    for change in (dict(quality_verified=False), dict(version="v2"), dict(verified_ms=102), dict(committed=102)):
        assert assess(doc(**change)).status == "unavailable"
    checks = iter((cut, None))
    with pytest.raises(PermissionError):
        interpret(cut, (doc(),), current=checks.__next__, now_ms=101)


@pytest.mark.parametrize(
    "horizon,reason",
    [("intraday", "unconfirmed-catalyst"), ("swing", "await-award"), ("ownership", "unchanged-thesis")],
)
def test_signed_filing_required_for_award(horizon, reason):
    original = notice()
    articles = tuple(notice(item="news" + str(i), citation="copy" + str(i), document_kind="news") for i in range(3))
    stories = tuple(doc(item=n.item, citation=n.citation, kind="news", signed=True, stage="signed") for n in articles)
    cut = view((original, *articles), snap=snapshot(horizon=horizon))
    first = interpret(cut, (doc(), *stories), current=lambda: cut, now_ms=101)
    assert first.reason == reason and not first.booked_revenue
    signed = notice(version="v2", change="amended", predecessor="v1", published_ms=41, citation="new")
    later = view((original, signed), snap=snapshot(horizon=horizon))
    updated = doc(version="v2", citation="new", stage="signed", signed=True)
    assert interpret(cut, (updated,), current=lambda: cut, now_ms=101).status == "unavailable"
    assert interpret(later, (updated,), current=lambda: later, now_ms=101).status == "confirmed"
    assert first.status == "unconfirmed"


def test_declared_primary_needs_verified_type_and_exact_document():
    for source, extraction in (
        (notice(), doc(content_sha256="f" * 64)),
        (notice(document_kind="news"), doc()),
        (notice(authoritative=False), doc()),
    ):
        cut = view((source,))
        assert interpret(cut, (extraction,), current=lambda cut=cut: cut, now_ms=101).status == "unavailable"
