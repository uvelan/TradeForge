"""Isolated quote-side replay. No broker or paper-ledger dependency."""
from .midnight_policy import calendar_gate
from .midnight_calendar import Calendar


def activation_priority(case):
    return case["decision"], case["branch"] != "short", case["id"]


def simulate(cases, q, minutes, close, cutoff, rules, cfg, calendar=None):
    next_free=0
    strict=cfg["target"]!="fixed_2R"
    scheduled=[c for c in cases if c["events"][-1]["state"]=="qualified"]
    for c in sorted(scheduled,key=activation_priority):
        activation=c["decision"]*1000+rules["latency_ms"]
        full_end=cutoff>=close
        if cutoff*1000 < activation:
            continue
        def record(ms,state,**fields):
            if c.get("variant") in ("reference","adaptive") and fields.get("reason") == "STALE_QUOTE":
                fields.update(last_quote_ms=previous, max_age_ms=cfg["quote_max_age_ms"])
            c["events"].append(dict(at=ms//1000,ms=ms,state=state,**fields))
        if activation<=next_free or activation>=close*1000:
            record(activation,"unfilled",reason="PAIR_BUSY" if activation<=next_free else "SESSION_END")
            continue
        p=c["plan"]
        sign=1 if c["branch"]=="long" else -1
        position=False
        previous=c["decision_quote"]["ms"] if c["decision_quote"] else activation
        record(activation,"order",entry=p["entry"],stop=p["stop"],target=p["target"])
        rows=q[:,0]
        begin=int(rows.searchsorted(activation))
        stop=int(rows.searchsorted(min(close,cutoff)*1000,"right"))
        # For time exit only, the first quote at/after close is executable.
        if full_end and stop<len(q) and (stop==0 or rows[stop-1]<close*1000):
            stop+=int(rows[stop]<=cutoff*1000)
        closed=False
        last_bar=c["decision"]
        calendar_cancel=None
        if strict and isinstance(calendar,Calendar):
            ccys=(c['symbol'][:3],c['symbol'][3:])
            window=cfg['news_exclusion_minutes']
            for stamp in (activation//1000,*calendar.changes(ccys,activation//1000,min(cutoff,close),window)):
                status=calendar_gate(calendar,ccys,stamp,window)
                if status!='PASS' and stamp<close:
                    calendar_cancel=(max(activation,stamp*1000),status)
                    break
        for i in range(begin,stop):
            ms,bid,ask=map(int,q[i])
            ref=dict(row=i,ms=ms,bid=bid,ask=ask)
            hit=lambda x,level: sign*(x-level)>=0
            entry_quote=ask if sign==1 else bid
            exit_quote=bid if sign==1 else ask
            # The extra quote after the session is for closing open positions only.
            # A pending limit must expire consistently even if replay advances past 05:00.
            if not position and ms > close*1000:
                break
            if calendar_cancel and not position and calendar_cancel[0]<=min(ms,previous+cfg['quote_max_age_ms']+1):
                record(calendar_cancel[0],'unfilled',reason=calendar_cancel[1])
                closed=True
                break
            if strict and not position and ms-previous>cfg['quote_max_age_ms'] and cfg['quote_max_age_ms']<rules['quote_gap_ms']:
                record(previous+cfg['quote_max_age_ms']+1,'unfilled',reason='STALE_QUOTE')
                closed=True
                break
            if ms-previous>rules["quote_gap_ms"]:
                record(previous+rules["quote_gap_ms"]+1,"unresolved",reason="QUOTE_GAP")
                closed=True
                break
            previous=ms
            thesis=False
            if strict:
                boundary=ms//180000*180
                if boundary>last_bar:
                    last_bar=boundary
                    latest=minutes.get(boundary-60)
                    far=c["entry_gap"]["lo" if sign==1 else "hi"]
                    thesis=latest is None or sign*(latest.c-far)<0 or sign*(latest.c-c["sweep"]["extreme"])<0
            if not position and 'retest' not in c and hit(p['entry'],bid):
                c['retest']=dict(at=ms//1000,ms=ms,quote=ref,basis='bid',executable=hit(p['entry'],entry_quote))
            if position:
                if hit(p["stop"],exit_quote):
                    reason,price="STOP",exit_quote
                elif hit(exit_quote,p["target"]):
                    reason,price="TARGET",p["target"]
                elif thesis or ms>=close*1000:
                    reason,price=("THESIS_EXIT" if thesis else "TIME_EXIT"),exit_quote
                else:
                    continue
                net=sign*(price-p["entry"])/p["risk"]
                record(ms,"closed",reason=reason,price=price,side="bid" if sign==1 else "ask",
                       quote=ref,net_R=net,fee_usd=0,extra_slippage_points=0)
                closed=True
                break
            if ms>=close*1000:
                record(close*1000,"unfilled",reason="SESSION_END")
                closed=True
                break
            if strict:
                reason=calendar_gate(calendar,[c["symbol"][:3],c["symbol"][3:]],ms//1000,cfg["news_exclusion_minutes"])
                if reason=="PASS" and (ask-bid>cfg["spread_max_points"] or (ask-bid)/p["risk"]>cfg["spread_max_risk_fraction"]):
                    reason="SPREAD_GATE"
                if reason=="PASS" and sign*(exit_quote-p["entry"])>=cfg["maximum_progress"]*abs(p["target"]-p["entry"]):
                    reason="EXHAUSTED_TARGET"
                if reason!="PASS" or thesis:
                    record(ms,"unfilled",reason=reason if reason!="PASS" else "THESIS_INVALID",quote=ref)
                    closed=True
                    break
            if hit(p["stop"],exit_quote):
                record(ms,"invalidated",reason="STOP_BEFORE_FILL",quote=ref)
                closed=True
                break
            if hit(p["entry"],entry_quote):
                record(ms,"filled",price=p["entry"],side="ask" if sign==1 else "bid",quote=ref,
                       spread=ask-bid)
                position=True
        if not closed:
            gap_deadline=previous+rules['quote_gap_ms']+1
            if calendar_cancel and not position and calendar_cancel[0]<=min(cutoff*1000,previous+cfg['quote_max_age_ms']+1):
                record(calendar_cancel[0],'unfilled',reason=calendar_cancel[1])
                closed=True
            elif strict and not position and previous+cfg['quote_max_age_ms']+1<=min(cutoff,close)*1000:
                record(previous+cfg['quote_max_age_ms']+1,'unfilled',reason='STALE_QUOTE')
            elif gap_deadline<=cutoff*1000 and (position or gap_deadline<close*1000):
                record(gap_deadline,'unresolved',reason='QUOTE_GAP')
            elif full_end and not position:
                record(close*1000,'unfilled',reason='NO_RETEST')
        last=c["events"][-1]
        # An unobservable open position occupies its pair until the session expires.
        next_free=close*1000 if not closed or last["state"]=="unresolved" else last.get("ms",last["at"]*1000)
