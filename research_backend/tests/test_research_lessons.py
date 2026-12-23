import pytest
from test_research_lab import ROOT, DAYS, api, cash_api, session  # noqa: F401

BASE = ROOT + "/practice-v2"


def begin(api, source):
    response = api.post(BASE + "?venue=NSE&source=" + source, json={})
    assert response.status_code == 200, response.text
    prompt = response.json()
    assert set(prompt) == {"id", "bars", "context", "cutoff", "missing"}
    assert len(prompt["bars"]) == 30 and max(b[0]+60000 for b in prompt["bars"]) == prompt["cutoff"]
    url = BASE + "/" + prompt["id"]
    assert api.get(url).json() == dict(prompt=prompt, reveal=None)
    assert api.get(ROOT+"/snapshot/NSE/"+prompt["id"]).status_code == 404
    assert api.get("/api/markets/reports/"+prompt["id"]).status_code in (404, 422)
    return url


@pytest.mark.parametrize("source,side,profitable", [("long","BUY",True), ("short","SELL",True),
                                                     ("loss","BUY",False), ("thin","BUY",True)])
def test_return_does_not_determine_process_score(api, source, side, profitable):
    path = begin(api, source)
    response = dict(side=side, trigger="range break", invalidation="range re-entry", risk=50, cost=10)
    reveal = api.post(path, json=response).json()
    assert (reveal["net"] > 0) == profitable
    assert (reveal["score"] == 100) == (source != "thin")
    assert len(reveal["bars"]) == 46 and not reveal["order_authority"]
    assert api.get(path).json()["reveal"] == api.post(path, json=response).json() == reveal
    assert api.post(path, json=dict(response, side="ABSTAIN")).status_code == 409


def test_missing_saved_history_and_correct_abstention(api):
    assert api.post(BASE+"?venue=NSE&source=saved",json={}).status_code == 404
    answer = dict(side="ABSTAIN", trigger="insufficient evidence",
                  invalidation="wait for confirmation", cost=0, risk=0)
    assert api.post(begin(api, "thin"), json=answer).json()["score"] == 100
    raw = session(DAYS[0])
    result = api.post(begin(api, "saved"), json=answer).json()
    assert result["revision"] == raw["id"]
    assert [b[1:] for b in result["bars"]] == [b[1:] for b in raw["bars"][:46]]
