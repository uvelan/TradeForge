"""Synthetic worked examples. Only closed observations and the selected step leave this module."""

from datetime import datetime
from hashlib import sha256
import json

from scripts.journal_examples import EXAMPLES


_CASES = {
    "fx": ("Gap geometry and trading costs", "indicator.fair_value_gap"),
    "india": ("A VWAP crossing and the daily target", "cash.signal.vwap"),
    "investment": ("A filing and a change of share units", "invest.split"),
    "agent": ("Three proposals at one cutoff", "agent.abstain"),
}
_MINUTE = 60_000
_MAX_AGE = 10_000


def cases() -> list[dict]:
    return [dict(id=k, title=title, method=method, variants=["A", "B", "C"])
            for k, (title, method) in _CASES.items()]


def _ms(iso):
    return int(datetime.fromisoformat(iso).timestamp()) * 1000


def _series(start, prices, scale=100):
    """Each timestamp is the availability instant at the end of an M1 bar."""
    return [dict(at_ms=start + i*_MINUTE, open=o/scale, high=h/scale, low=l/scale, close=c/scale,
                 **({"volume": volume[0]} if volume else {}))
            for i, (o, h, l, c, *volume) in enumerate(prices, 1)]


def _step(at, title, text, facts, levels=(), **extra):
    return dict(at_ms=at, title=title, text=text,
                facts=[dict(label=k, value=str(v)) for k, v in facts],
                levels=[dict(label=k, price=v) for k, v in levels], **extra)


def _story(symbol, bars, question, choices, answer, explanation, decision_step, steps, *,
           decimals=2, peer_symbol=None, peer=()):
    return dict(symbol=symbol, decimals=decimals, bars=bars, peer_symbol=peer_symbol, peer=peer,
                question=question, choices=choices, answer=choices[answer], explanation=explanation,
                decision_step=decision_step, steps=steps)


def _fx(variant):
    x = EXAMPLES["A"]
    start = _ms("2026-02-04T08:00:00+00:00")
    points = [list(row) for row in x["ohlc_points"]]
    if variant == "C":
        points[2][2] = points[0][1]
    points.append([110100, 110120, 110020, 110030])
    bars = _series(start, points, 100000)
    peer = _series(start, [(126200, 126245, 126170, 126220), (126220, 126300, 126190, 126285),
                           (126285, 126340, 126200, 126230), (126230, 126240, 126130, 126155)], 100000)
    high, low = points[0][1], points[2][2]
    pip = x["points_per_pip"]
    gap = low > high
    zone = {"zone": dict(low=high/100000, high=low/100000)} if gap else {}
    ask, stop, target = x["entry_ask"], x["stop_bid"], x["targets_bid"][int(variant == "B")]
    cost = x["extra_cost_points"]
    reward, risk = target-ask-cost, ask-stop+cost
    passed = reward >= risk*x["minimum_multiple"]
    ratio = f"{reward//pip} ÷ {risk//pip} ≈ {reward/risk:.2f}"
    levels = [("Ask", ask/100000), ("Stop bid", stop/100000), ("Target bid", target/100000)]
    reason = ("Equal wick prices leave no gap. A later quote cannot create the missing separation." if not gap else
              f"The third low cleared the first high by six pips. After costs, {ratio}. "
              + ("That clears 2.00. Exposure, sizing and session checks still apply." if passed else
                 "That falls short of the 2.00 minimum."))
    m = _MINUTE
    return _story("EURUSD", bars, "Does the retest meet both the strict gap and net reward rules?",
        ["No strict gap", "Gap, but too little net reward", "Both checks pass"],
        0 if not gap else 2 if passed else 1, reason, 3, [
            _step(start+2*m, "Mark the first high",
                  "Compare two closed M1 bid candles. Find the first wick high. GBPUSD shares the same clock "
                  "and provides context only.", [("Price side", "Bid"), ("One pip", "0.0001")]),
            _step(start+2*m+30_000, "Wait for candle three",
                  "The third candle is still forming. Its low can change until the minute ends.",
                  [("Latest bid", "1.1014"), ("Third candle", "Provisional")], [("First high", high/100000)]),
            _step(start+3*m, "Compare the wicks",
                  "A bullish gap requires the third low to be strictly higher than the first high. "
                  "Only a later ask inside that interval can test this entry rule.",
                  [("First high", "1.1000"), ("Third low", f"{low/100000:.4f}"),
                   ("Separation", f"{(low-high)//pip} pips")], [("First high", high/100000)], **zone),
            _step(start+4*m, "Price the proposal",
                  "The long would enter at the ask and exit at a bid. Subtract one pip from gross reward and "
                  "add one to gross risk. Those quotes already include the spread.",
                  [("Ask", "1.1004"), ("Stop bid", "1.0994"), ("Target bid", f"{target/100000:.4f}"),
                   ("Gross risk", "10 pips"), ("Gross reward", f"{(target-ask)//pip} pips"),
                   ("Minimum net R:R", "2.00")], levels, **zone),
            _step(start+4*m+1_000, "Check the exact amounts",
                  "Compare the gain with twice the loss before rounding. A reward test alone never creates a fill.",
                  [("Net reward", f"{reward//pip} pips"), ("Net risk", f"{risk//pip} pips"),
                   ("Net R:R", ratio), ("Executed quantity", "0")], levels, **zone),
        ], decimals=5, peer_symbol="GBPUSD", peer=peer)


def _vwap(rows):
    # Typical prices are compared without rounding to a tick.
    return sum((h+l+c)*v for _, h, l, c, v in rows), 3*sum(row[-1] for row in rows)


def _reclaim(rows):
    window = rows[-6:-1]
    weighted, den = _vwap(window)
    return (window[-1][3]*den <= weighted < rows[-1][3]*den
            and rows[-1][4]*len(window)*3 >= den)


def _india(variant):
    x = EXAMPLES["B"]
    start = _ms("2026-02-04T09:15:00+05:30")
    m = _MINUTE
    simple = [(10000, 10020, 9980, 10000, 100), (10000, 10500, 10000, 10100, 200),
              (10100, 10200, 9950, 10150, 100)]
    sample = [r[1:] for r in x["bars"]]
    if variant == "C":
        sample[-2] = x["no_cross_previous"][1:]
    later = [(10160, 10210, 10140, 10190, 140), (10190, 10270, 10180, 10260, 160),
             (10260, 10390, 10250, 10380, 150), (10380, 10380, 10110, 10120, 200),
             (10120, 10370, 10120, 10360, 220)]
    bars = _series(start, simple+sample+later)
    weighted, den = _vwap(sample[:-1])
    vwap = weighted/den/100
    cross = _reclaim(sample)
    age = 12_000 if variant == "B" else 1_000
    entered = cross and age <= _MAX_AGE
    ask, fee = x["entry_paise"], x["cost_paise_per_share"]
    gross = sum(n*(price-ask) for n, price in x["exits"])
    size = sum(n for n, _ in x["exits"])
    net = gross-size*fee
    wins = int(entered and net > 0)
    reference = [("Five-bar VWAP", vwap)]
    proposal = [("Ask", ask/100), ("Stop", 100.60), ("Target", 103.80)]
    explanation = ("The prior close was already above the reference. This is not a new crossing." if not cross else
                   "The closing test passed. A 12-second-old ask exceeds the 10-second limit." if not entered else
                   "The previous close was at or below VWAP, the sixth finished above it, and both volume "
                   "and quote age qualify. The exercise assumes sufficient cash and risk capacity.")
    return _story("NSE DEMO", bars, "Which action fits the crossing and quote checks?",
        ["Simulate ten shares", "Skip for quote age", "Skip for no fresh cross"],
        0 if entered else 1 if cross else 2, explanation, 6, [
            _step(start+2*m, "Build a running average",
                  "In this three-bar warm-up, typical price is the average of high, low and close. "
                  "Weight ₹100 by 100 shares and ₹102 by 200 shares.",
                  [("Bar two close", "₹101.00"), ("Running VWAP", "₹101.33")], [("Running VWAP", 304/3)]),
            _step(start+2*m+30_000, "A print inside the minute",
                  "The price is above the earlier average, but this minute can still reverse. Wait for the close.",
                  [("Latest trade", "₹101.45"), ("Candle", "Forming")]),
            _step(start+3*m, "Finish the short example",
                  "The third typical price is ₹101 on 100 shares. The close crosses above the new average. "
                  "This illustrates the arithmetic. The cash rule uses a longer window.",
                  [("Weighted total", "₹40,500"), ("Shares", "400"), ("VWAP", "₹101.25"),
                   ("Close", "₹101.50")], [("Running VWAP", 101.25)]),
            _step(start+8*m, "Build the app’s five-bar reference",
                  "Start a separate five-minute window after the warm-up. Multiply each typical price by its "
                  "volume, add the products and divide by total volume. Keep the next candle out of the average.",
                  [("Weighted total", "₹60,750"), ("Shares", "600"), ("VWAP", f"₹{vwap:.2f}"),
                   ("Previous close", f"₹{sample[-2][3]/100:.2f}")], reference),
            _step(start+8*m+30_000, "Observe the unfinished signal",
                  "A tick above the line cannot establish a completed crossing. The rule also needs at least "
                  "the average volume of those five minutes.", [("Latest trade", "₹101.50"),
                  ("Volume so far", "75 shares"), ("Required", "120 shares")], reference),
            _step(start+9*m, "Read the sixth close",
                  "Look for a previous close at or below the fixed reference followed by a close strictly above it.",
                  [("Previous", f"₹{sample[-2][3]/100:.2f}"), ("Reference", f"₹{vwap:.2f}"),
                   ("Close", "₹101.50"), ("Volume", "150 shares")], reference),
            _step(start+9*m+15_000, "Check the ask",
                  "An entry also needs a recent executable ask. Assume capacity for ten shares. With ₹0.05 "
                  "extra cost on either outcome, the proposal offers ₹2.15 for ₹1.05 of risk.",
                  [("Ask", "₹101.60"), ("Quote age", f"{age//1000} s"), ("Maximum age", "10 s"),
                   ("Previous close", f"₹{sample[-2][3]/100:.2f}"), ("Close", "₹101.50"),
                   ("Minimum net R:R", "2.00"), ("Proposed net R:R", "2.05")], reference+proposal),
            _step(start+10*m, "Track the position",
                  "The permitted ask establishes the simulated cost basis." if entered else
                  "Keep watching the market. This proposal expired without a simulated position.",
                  [("Shares held", size if entered else 0), ("Wins", 0)], proposal if entered else ()),
            _step(start+11*m, "At ₹102.60",
                  "Five shares close for a ₹5 gross gain. Five remain open, so the daily count stays at zero."
                  if entered else "A market price alone creates no sale. There were no shares to close.",
                  [("Shares held", 5 if entered else 0), ("Wins", 0)], proposal if entered else ()),
            _step(start+12*m, "Reconcile the episode",
                  "The other five shares close at ₹103.80 for ₹11 gross. Deduct ₹0.50 in total costs once "
                  "the entire position is flat." if entered else "The path remains observational. Do not credit "
                  "the account for an entry that never occurred.",
                  [("Shares held", 0), ("Gross", f"₹{gross/100:.2f}" if entered else "₹0.00"),
                   ("Net", f"₹{net/100:.2f}" if entered else "₹0.00"), ("Wins", wins)]),
            _step(start+14*m, "Restore the same session",
                  "The next close reclaims its own rolling reference. Daily win target reached. Keep this "
                  "signal in shadow after a restart." if wins else "A fresh crossing deserves a new quote and "
                  "risk check. The skipped proposal contributed no wins.",
                  [("Next reclaim", "Yes" if _reclaim(sample+later) else "No"), ("Wins", wins),
                   ("Daily target", 1), ("Entry lock", "WIN_TARGET_REACHED" if wins else "None")]),
        ])


def _investment(variant):
    x = EXAMPLES["C"]
    times = [_ms(f"2026-02-{date:02}T15:30:00+05:30") for date in (2, 3, 4, 5)]
    price = x["price_paise"]//100
    eps = x["earnings_paise"]//100
    shares = x["shares"]
    factor = x["split_factor"]
    units = shares*factor
    mark = price//factor + (20 if variant == "C" else 0)
    known = variant != "B"
    quotes = [(398, 405, 396, price), (400, 402, 395, price),
              (200, mark+2, 198, mark), (mark, mark+2, mark-2, mark)]
    bars = [dict(at_ms=at, open=o, high=h, low=l, close=c) for at, (o, h, l, c) in zip(times, quotes)]
    multiple = mark*factor/eps if known else None
    explanation = ("At the cutoff the filing has not been published. There is no verified denominator."
                   if not known else f"Compare ₹{mark} with annual earnings of ₹{eps//factor} on the new basis. "
                   + ("The share count doubled and total value stayed ₹4,000. The multiple is still 20."
                      if mark*factor == price else
                      "The split alone would give ₹200. The move to ₹220 raises the multiple to 22."))
    filing = [("Filing", "Published · F1" if known else "Pending"),
              ("Annual EPS", f"₹{eps}" if known else "Unavailable")]
    after = [("Action ID", "SPLIT-7"), ("Shares", units), ("Raw mark", f"₹{mark}"),
             ("Holding value", f"₹{units*mark:,}")]
    return _story("NSE EXAMPLE", bars, "How does the P/E compare with 20 at the split-day close?",
        ["It stays at 20", "It rises to 22", "It cannot be calculated", "It falls to 10"],
        2 if not known else 0 if multiple == 20 else 1, explanation, 2, [
            _step(times[0], "Separate the report date from publication",
                  "Ten shares trade at ₹400. The reporting period has ended, but the annual filing has "
                  "not arrived. A market quote cannot supply earnings.",
                  [("Shares", shares), ("Holding value", "₹4,000"), ("Annual EPS", "Unavailable")]),
            _step(times[1], "Check the publication clock",
                  "Use only the filing available at this close. Divide market price by positive annual "
                  "earnings per share on the same share basis.",
                  [*filing, ("Price", "₹400"), ("P/E", "20" if known else "Unavailable")]),
            _step(times[2], "Apply a two-for-one split",
                  "Each old share becomes two. Compare the raw and adjusted charts. Express any available "
                  "earnings on the new share basis before dividing.",
                  [*after, ("EPS on original basis", "₹20" if known else "Unavailable")],
                  [("Split-only reference", price/factor)], split_at=times[2]),
            _step(times[2]+60_000, "Receive the same action again",
                  "SPLIT-7 already changed this lot. A repeated notice adds no shares and realizes no gain or loss."
                  + ("" if known else " Filing F1 now arrives with annual EPS of ₹20 on the old basis."),
                  [*after, ("Shares added again", 0), ("Comparable EPS", "₹10"),
                   ("P/E now", f"{mark/10:.2f}")], split_at=times[2]),
            _step(times[3], "Read the amendment on its own date",
                  "Filing F2 replaces F1 with ₹22 of earnings per original share. Rewind to check the earlier "
                  "evidence. One ratio cannot establish earnings quality or future growth.",
                  [("Filing", "F2"), ("Comparable EPS", "₹11"), ("P/E now", f"{mark/11:.2f}"),
                   ("Shares", units)], split_at=times[2]),
        ])


def _agent(variant):
    start = _ms("2026-02-04T10:00:00+05:30")
    m = _MINUTE
    # A and B share every observation up to the simulated entry. C has a viable
    # proposal at the threshold but no executable later quote.
    target = 10240 if variant == "C" else 10220
    reward, risk = target-10010-10, 10010-9910+10
    eligible = reward >= 2*risk
    fresh = variant != "C"
    up = variant != "B"
    last = (10000, 10250, 9990, 10220) if up else (10000, 10010, 9900, 9910)
    bars = _series(start, [(9900, 9970, 9880, 9960), (9960, 10020, 9950, 9990),
                           (9990, 10010, 9970, 10000), last])
    proposal = [("A · net reward / risk", f"₹{reward/100:.2f} / ₹1.10"),
                ("B · confirmation", "Missing"), ("C · active positions", "3 of 3")]
    levels = [("Proposed ask", 100.10), ("Stop bid", 99.10), ("Target bid", target/100)]
    reason = ("Only A meets the minimum exactly. It still needs a fresh subsequent ask."
              if eligible else "No eligible trade. A offers less than twice its risk after costs. "
              "B lacks confirmation and C has no free slot.")
    return _story("NSE SAMPLE", bars, EXAMPLES["D"]["question"],
        ["Proposal A", "Proposal B", "Proposal C", "Wait"], 0 if eligible else 3, reason, 2, [
            _step(start+m, "Freeze one event",
                  "Compare candidates on the same observation clock. Each one needs sufficient net reward, "
                  "confirmation and room under its own portfolio limits.",
                  [("Minimum net R:R", "2.00"), ("Proposals", 3)]),
            _step(start+2*m, "Calculate proposal A",
                  "For one share, compare the proposed ask with the stop and target bids. Subtract ₹0.10 "
                  "from gross upside and add ₹0.10 to downside.",
                  [("Ask", "₹100.10"), ("Stop", "₹99.10"), ("Target", f"₹{target/100:.2f}")], levels),
            _step(start+3*m, "Choose at the cutoff",
                  "A needs at least twice its net risk. B requires peer confirmation. C would need a fourth "
                  "slot in a three-position book. Assume every unlisted check passed.",
                  proposal, levels),
            _step(start+3*m+15_000, "Check the later ask",
                  "A separate shadow replay tests A without changing the portfolio. The fresh ask supports "
                  "a simulated entry." if fresh else "The ask is 12 seconds old. It cannot establish a simulated "
                  "entry under the 10-second limit.",
                  [("Ask age", "1 s" if fresh else "12 s"), ("Shadow entry", "₹100.10" if fresh else "None"),
                   ("Actual orders", 0)], levels),
            _step(start+4*m, "Review the later observation",
                  "The rally cannot establish a result without a valid entry." if not fresh else
                  "The shadow exit at the target gains ₹2.00 after costs. The earlier rejection remains valid."
                  if up else "The shadow stop loses ₹1.10 after costs. This outcome cannot change the original checks.",
                  [("Shadow outcome", "Unknown" if not fresh else "Missed winner" if up else "Avoided loss"),
                   ("Exit bid", "Unavailable" if not fresh else "₹102.20" if up else "₹99.10"),
                   ("Actual orders", 0)], levels),
        ])


def _compile():
    records = {}
    for key, build in (("fx", _fx), ("india", _india), ("investment", _investment), ("agent", _agent)):
        for variant in ("A", "B", "C"):
            story = build(variant)
            story.update(id=key, method=_CASES[key][1], variant=variant, mode="SYNTHETIC", order_authority=False)
            # Store immutable bytes so that a UI projection cannot corrupt a subsequent rewind.
            encoded = json.dumps(story, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            records[key, variant] = encoded, sha256(encoded).hexdigest()
    return records


_RECORDS = _compile()


def frame(case: str, variant: str, step: int, revealed: bool = False) -> dict:
    """Project one evidence cutoff. The caller owns authorization to reveal an answer."""
    if (type(case) is not str or type(variant) is not str or (case, variant) not in _RECORDS
            or type(step) is not int or step < 0 or type(revealed) is not bool):
        raise ValueError("Invalid practice selection")
    encoded, revision = _RECORDS[case, variant]
    story = json.loads(encoded)
    steps = story.pop("steps")
    decision = story["decision_step"]
    step = min(step, len(steps)-1 if revealed else decision)
    if not revealed or step < decision:
        del story["answer"], story["explanation"]
    current = steps[step]
    at = current["at_ms"]
    for field in ("bars", "peer"):
        story[field] = [bar for bar in story[field] if bar["at_ms"] <= at]
    split_at = current.pop("split_at", None)
    if split_at is not None:
        story["adjusted_bars"] = [
            {k: v if k == "at_ms" or row["at_ms"] >= split_at else v/2 for k, v in row.items()}
            for row in story["bars"]]
    return dict(story, step=step, count=len(steps), revision=revision, **current)
