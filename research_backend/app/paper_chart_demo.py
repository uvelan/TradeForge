"""Pure teaching timeline. Prices, mark times, quantities, costs and fills are invented."""
from .markets.contracts import check, digest
from .paper_chart_history import marker

START = 1770181200000  # 2026-02-04 05:00 UTC
M = 60000
AT = (START+12*M+2000, START+12*M+2600, START+13*M+2000, START+14*M+2000)
# Venue, symbol, minute bid ticks, signed size, request price, stop, target.
EXAMPLES = (
    ("FX","EURUSD",[109850,109900,109860,109960,109900,109940,109950,109960,109970,110000,
                     110080,110120,110120,110300,110435],1000,110126,110026,110426),
    ("FX","GBPUSD",[125360,125390,125330,125310,125340,125320,125360,125345,125360,125340,
                     125290,125220,125220,125170,125100],-1000,125219,125319,124919),
    ("NSE","SYNTH",[9900,9950,9980,9940,9990,10000,10100,10100,10100,10100,10100,10200,
                     10200,10320,10340],10,10210,10110,10510),
    ("BSE","SAMPLE",[20500,20400,20450,20510,20480,20500,20530,20510,20500,20510,20540,20510],
     0,None,None,None),
)


def _bar(index, bids, closed):
    bid = bids[index]
    # Preserve the zone boundary candles. A candle first seen forming keeps
    # its original opening tick after it closes.
    offset = (5 if index and bids[index-1] > bid else -5) if index < 12 else 0
    if 0 < index < 12 and index not in (9,11) and bids[index-1] != bid:
        offset = bids[index-1] - bid
    def side(price):
        return dict(open=price+offset, high=max(price+10,price+offset+5) if closed else price,
                    low=min(price-10,price+offset-5) if closed else price, close=price)
    return dict(start_ms=START+index*M, end_ms=START+(index+1)*M, closed=closed, count=4 if closed else 1,
                gap=False, bid=side(bid), ask=side(bid+5))


def example(receipt):
    pins = [digest(["PAPER_CHART_DEMO_V1", EXAMPLES, at]) for at in AT]
    check(receipt is None or receipt in pins, "Unknown demo receipt", 409)
    step = pins.index(receipt) if receipt else len(AT)-1
    rows = [dict(receipt=pins[i], at=AT[i], markers=[]) for i in range(step+1)]
    lanes = []
    now = AT[step]
    for venue, symbol, bids, size, entry, stop, target in EXAMPLES:
        identity = digest(["DEMO", venue, symbol])
        fx = venue == "FX"
        count = (now-START)//M
        visible = bids[:count+1]
        bars = [_bar(i,visible,i<count) for i in range(len(visible))]
        zones = []

        def add(i, stage, price=None, quantity=None, reason=None):
            if i <= step:
                rows[i]["markers"].append(marker(pins[i], identity, venue, symbol, AT[i], stage, price=price,
                                                quantity=quantity, reason=reason, lesson="paper.reservations.v1"))

        if size:
            add(0,"SETUP", bids[11])
            if fx:
                low, high = sorted((bids[9],bids[11]))
                zones.append(dict(start_ms=START+9*M, end_ms=START+12*M, low=low+10, high=high-10))
                add(0,"ZONE", low+10)
            add(0,"PROPOSAL", entry, abs(size))
            add(0,"STOP", stop)
            add(0,"TARGET", target)
            add(0,"RESERVED", entry, abs(size))
            add(1,"OPEN", entry, abs(size))
        else:
            add(0,"BLOCKED", reason="STALE")
        if symbol == "SYNTH":
            add(2,"REDUCED", 10315, 5, "PARTIAL")
        if symbol == "EURUSD":
            add(3,"CLOSED", 110434, 1000, "TARGET")
            add(3,"WIN_LOCK", reason="WIN_TARGET_REACHED")

        won = symbol == "EURUSD" and step == 3
        reduced = symbol == "SYNTH" and step >= 2
        quantity = 0 if won or step == 0 else 5 if reduced else size
        status = ("BLOCKED" if not size else "RESERVED" if step == 0 else "CLOSED" if won else
                  "REDUCED" if reduced else "OPEN")
        reason = "STALE" if not size else "WIN_TARGET_REACHED" if won else "PARTIAL" if reduced else None
        bid = visible[-1]
        observed = now-200 if size else START+11*M+1000
        mark = bid if quantity >= 0 else bid+5
        unrealized = (mark-entry)*quantity//(1000 if fx else 1) if quantity else 0
        active = bool(size and not won)
        markers = [m for row in rows for m in row["markers"] if m["identity"] == identity]
        lanes.append(dict(identity=identity, venue=venue, symbol=symbol, source="SYNTHETIC", currency="USD" if fx else "INR",
                          scale=100000 if fx else 100, strategy="FX_GAP_V1" if fx else "CASH_TREND_V1",
                          receipt=pins[step], decision_ms=markers[-1]["at_ms"], status=status, reason=reason,
                          fresh=bool(size), age_ms=now-observed, observed_ms=observed, bid=bid, ask=bid+5,
                          bars=bars, markers=markers, zones=zones, peers=[], shadow=[], entry=entry if active else None,
                          stop=stop if active else None, target=target if active else None,
                          planned_rr_bps=30000 if active else None, effective_rr_bps=26700 if active else None,
                          open_risk=(109 if fx else 525 if reduced else 1050) if active else 0,
                          realized=300 if won else 500 if reduced else -4 if quantity and fx else 0,
                          unrealized=unrealized, quantity=quantity, attempts=int(bool(size)), wins=int(won),
                          targets=int(won), win_target=1, max_attempts=3,
                          session_id="FX:2026-02-03" if fx else venue+":2026-02-04"))
    return rows, lanes
