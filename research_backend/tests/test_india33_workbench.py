import csv
import io
import json

import pytest

from research_backend.app.india33.workbench import build, render


def test_end_to_end_disabled_workbench():
    report = build()
    assert report["authority"] is False and report["allocation_paise"] == 0
    assert set(report["screens"]) == {"swing", "intraday", "ownership"}
    assert [len(v) for v in report["screens"].values()] == [10, 10, 24]
    assert all(i["verdict"] == "HOLD" and not i["enabled"] for i in report["qualification"].values())
    for horizon in ("swing", "intraday"):
        run = report["runs"][horizon]
        assert run["issuer"] == report["screens"][horizon][0]["issuer"]
        assert run["arms"]["time"]["exit"] == "timer"
        assert run["arms"]["bracket"]["exit"] == "stop"
        for item in run["arms"].values():
            assert 0 < item["lock"] <= 100000 and item["outstanding"] > 0 and not item["hold"]
            assert item["cash"] + item["outstanding"] == 100000 - item["loss"]
    assert len(list(csv.DictReader(io.StringIO(render(report, "csv"))))) == 44
    assert "HOLD" in render(report, "md")
    assert json.loads(render(report, "json"))["profile"] == "synthetic"
    report["screens"]["ownership"][0]["issuer"] = "=1+1</script>"
    assert "'=1+1" in render(report, "csv")
    html = render(report, "html")
    assert "=1+1</script>" not in html and "__EVIDENCE__" not in html
    assert "connect-src 'none'" in html
    report["authority"] = True
    with pytest.raises(ValueError):
        render(report, "json")
    with pytest.raises(ValueError):
        build(b"unrecognized price source")
