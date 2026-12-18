from datetime import date

import numpy as np
import pytest
from pydantic import ValidationError

from research_backend.app.crt_ranges import Comparisons, fib, in_half, reclaim, reference, retrace, timed
from research_backend.app.crt_sessions import bounds
from research_backend.app.drawings import Drawing
from research_backend.app.midnight_market import Bar


@pytest.mark.parametrize("n",[20,40,60])
def test_reference_requires_n_complete_prior_days(n):
    history = [(i*86400,Bar(i*86400,110,130+i,100,110,1)) for i in range(n+1)]
    raid = n*86400+7200
    assert reference(history[1:],raid,n) is None
    ref = reference(history,raid,n)
    assert ref["high"] == 130+n-1
    assert reclaim(dict(raid=dict(h=ref["high"]+1,c=101),direction="short"),ref)
    assert not reclaim(dict(raid=dict(l=100,c=101),direction="long"),ref)
    history[-2] = (history[-2][0],None)
    assert reference(history,raid,n) is None


def test_fib_freezes_leg_at_decision_and_uses_exact_tick():
    assert retrace(100,200)==138 and retrace(200,100)==162
    case = dict(session="2026-02-04", start=0, direction="long", confirmed=60, level_time=0,
                first=dict(h=250,l=105),raid=dict(l=100),key=110,key_time=0,stop=99,target=250)
    bars = [Bar(0,130,200,125,180,1),Bar(60,180,245,117,155,1)]
    q = np.array([[60001,137,138],[60002,250,251]])
    result = fib(case,bars,60,q,3600,None)
    assert result == fib(case,bars[:1],60,q,3600,None)
    assert result["entry"]==138 and result["status"]=="target"
    assert in_half(result) and not in_half(dict(result,direction="short"))


def test_window_expiry_only_limits_entry_not_exit():
    start,end = bounds(date(2026,1,7),"SB AM")
    base=dict(armed=start,confirmed=start,entry=105,stop=90,target=130,start=start,direction="long")
    q = np.array([[end*1000-1,104,105],[end*1000,130,131]])
    assert timed(base,q,14400,None,True)["status"] == "target"
    q[0,0]+=1
    assert timed(base,q,14400,None,True)["status"] == "expired"


def test_preset_is_only_valid_on_fib_and_legacy_books_omit_it():
    original=dict(id="a"*36,kind="fib",anchors=[dict(time=i,price=str(100+i)) for i in (1,2)],
                  color="#111111",created_at=1,updated_at=1)
    assert "fib_preset" not in Drawing(**original).model_dump(exclude_none=True)
    assert Drawing(**original,fib_preset="retrace").fib_preset=="retrace"
    with pytest.raises(ValidationError):
        Drawing(**dict(original,kind="ray"),fib_preset="extensions")


def test_combination_drops_wrong_half_and_never_reuses_a_nonqualifying_fill():
    start,_=bounds(date(2026,1,7),"NY AM")
    base=dict(session="2026-01-07",start=start,direction="long",key_time=0,key=110,
              first=dict(l=100,h=140),raid=dict(l=95,t=start-14400),stop=94,target=140,
              confirmed=start+900,level_time=start,entry=110)
    bars=[Bar(start,105,135,102,125,1)]
    q=np.array([[(start+1200)*1000+1,104,105],[(start+1201)*1000,140,141]])
    model=Comparisons()
    for price in (105,130):
        order=dict(base,armed=start+1200,entry=price,zone=dict(kind="FVG"),r=99,status="target")
        study={"BOTH":{"FVG":dict(order,intermediate=start+900,confirmed=start+1080)}}
        model.add("MSS",base,order,study,([],[],q,180,None),bars,900,q,14400,None)
    first,second=model.rows["MSS"]["All phases"]
    assert first["clock"]=="NY AM" and first["r"]==pytest.approx(35/11)
    assert second["status"]=="wrong_half" and "fill_ms" not in second and "r" not in second
