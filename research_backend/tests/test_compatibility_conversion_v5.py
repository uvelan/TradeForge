import pytest
from fastapi import HTTPException
from test_holdings import holdings, post, start
from test_holdings import profile as profile


@pytest.mark.parametrize(("source", "expected"), [("INR", [-1001, 12]), ("USD", [82917, -1001])])
def test_one_practice_conversion(source, expected):
    base = start(usd=10000)
    fields = dict(source=source, amount=999, rate_num=83, rate_den=1, fee=2)
    result = post("CONVERT", 22, key="convert1", **fields)
    assert [row["exchanged"] for row in result["cash"]] == expected
    assert sum(row["fees"] for row in result["cash"]) == 2
    event = dict(kind="CONVERT", day="2026-01-22", key="convert1", **fields)
    try:
        holdings.apply(holdings.Apply(portfolio="user", expected_head=base["head"], consent=True, event=event))
    except HTTPException as exc:
        assert exc.status_code == 409
    assert holdings.current("user") == result
    with pytest.raises(HTTPException):
        post("CONVERT", 22, source="INR", amount=1, rate_num=83, rate_den=1, fee=2)
    assert holdings.current("user") == result
