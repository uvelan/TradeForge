"""Reviewed scope of the v1 teaching library. All examples use invented inputs.

The source path identifies the rule being explained. Prerequisites are method
IDs. This is a curated subset of the inventory and confers no trading authority.
"""

BOTH = "FX and India"
FX = "FX"
INDIA = "India"
APP = "research_backend/app/"
CASH = APP + "markets/"


def _lesson(title, aliases, market, timeframe, source, *, prerequisites=(), difficulty="Beginner",
            horizon="Intraday", summary, rule, example, near_miss, limits, live):
    return dict(title=title, aliases=aliases, market=market, timeframe=timeframe, source=source,
                difficulty=difficulty, horizon=horizon, prerequisites=list(prerequisites),
                summary=summary, rule=rule, example=example, near_miss=near_miss, limits=limits, live=live)


LESSONS = {
    "data.ohlc": _lesson(
        "Reading a candle", ["OHLC", "open high low close", "bar aggregation"], BOTH,
        "M1 and larger bars", CASH + "feature_readiness.py",
        summary="A candle summarizes one price series over a fixed interval. Its body joins the open and close. "
                "Its wicks reach the extremes.",
        rule="Keep bids and asks separate. Group consecutive completed minutes using the first open, maximum high, "
             "minimum low and last close.",
        example="Two bid minutes have opens of 100 and 102, highs of 103 and 105, lows of 99 and 101, and closes "
                "of 102 and 104. The complete two-minute candle reads 100, 105, 99, 104.",
        near_miss="A missing second minute leaves this candle incomplete even if the following minute has a price.",
        limits="The four values cannot tell you whether the high or low came first.",
        live="Read the price side and end time on a saved readiness check. Its chart shows closes only."),
    "data.spread": _lesson(
        "The cost of crossing the spread", ["bid", "ask", "spread", "two-sided quote"], BOTH,
        "One quote", APP + "paper_budget.py",
        summary="The ask is the price offered to a buyer. The bid is the price available to a seller.",
        rule="Subtract bid from ask in the instrument’s price units. A simulated market buy starts at the ask. "
             "A sale starts at the bid, before adverse slippage.",
        example="A ₹101.55 bid and ₹101.60 ask are ₹0.05 apart. Immediately reversing ten shares at unchanged "
                "quotes costs ₹0.50 before fees.",
        near_miss="If the latest trade was ₹101.50, that price alone tells you neither side of the current book.",
        limits="A displayed price does not establish the available quantity or guarantee a fill.",
        live="Compare both sides from the same quote. The readiness spread is the latest spread at the cutoff."),
    "instrument.mapping.v1": _lesson(
        "Which instrument does this symbol mean?",
        ["ISIN", "ticker", "provider alias", "tick size", "mapping version", "UNKNOWN_LISTING",
         "UNVERIFIED_MAPPING", "IDENTITY_MISMATCH", "MAPPING_CHANGED", "OFF_TICK"], BOTH,
        "Dated registry", CASH + "instrument_registry.py", horizon="Setup",
        summary="A symbol is a label. The registry connects a venue and instrument to the provider’s identifier "
                "and the price and quantity units for that date.",
        rule="FX identity uses venue and pair. Indian cash identity uses venue and ISIN. Check the dated listing, "
             "provider alias, mapping version and permitted use before interpreting a quote.",
        example="The same security on NSE and BSE has two venue identities. With a scale of 100, a quote of "
                "10160 means ₹101.60. A tick of five paise divides that price exactly.",
        near_miss="A familiar ticker with a different ISIN fails the identity check. A Kite token that differs "
                  "from the dated listing also blocks the mapping.",
        limits="Matching an alias establishes neither entitlement to data nor permission to trade.",
        live="Inspect the registered venue, date, alias, quote age and reasons in the instrument check."),
    "operations.ownership.v1": _lesson(
        "One running owner per profile", ["supervisor", "watchdog", "lock", "profile", "heartbeat", "restart"],
        BOTH, "Process lifetime", "tradeforge/supervisor_lock.py", horizon="Operations",
        summary="The profile lock prevents two independent API processes from writing the same local profile.",
        rule="The API acquires exclusive locks for its storage roots. A mounted research API can reuse its "
             "parent’s ownership inside the same task. Closing a handle releases its lock.",
        example="Process A owns the storage and research directories. Process B uses another port but the same "
                "research directory. Its attempt to take ownership fails.",
        near_miss="After a crash the lock file can remain on disk. Its presence alone cannot prove a process is alive.",
        limits="Never delete the lock file to force a restart. Ownership alone says nothing about quote freshness.",
        live="Compare the operator’s requested state with the current owner and heartbeat in local health."),
    "capture.rotation.v1": _lesson(
        "How a recording continues across segments",
        ["rolling capture", "cursor", "CAPTURE_ENABLED", "CAPTURE_STOPPED", "SEGMENT_ROTATED", "FEED_GAP",
         "FEED_AVAILABLE", "HISTORY_REVISED", "NO_TICKS"], BOTH, "Ticks and receipt times",
        CASH + "stream_store.py", horizon="Operations", prerequisites=("instrument.mapping.v1",),
        summary="The recorder stores a continuing sequence in smaller segments. A new segment preserves the "
                "connection to earlier evidence.",
        rule="Before appending an accepted row, rotate if the prior segment reached its row limit or the new "
             "receipt reaches the segment duration. Keep sequence numbers increasing across boundaries.",
        example="With a two-row limit, accepted observations 1 and 2 occupy the first segment. Observation 3 "
                "opens the second. A replay after sequence 2 starts with observation 3.",
        near_miss="An identical overlapping observation is a duplicate. A changed price for the same occurrence "
                  "creates a revision, preserving the earlier evidence.",
        limits="A quiet FX poll can return NO_TICKS. It supplies no fresh price and cannot fill a missing minute.",
        live="Compare the sequence, segment count and gap events. Rotation by itself signals no interruption."),
    "capture.readiness.v1": _lesson(
        "Can these symbols be compared yet?",
        ["warm-up", "closed bar", "FEATURES_READY", "FEATURES_BLOCKED", "PRIMARY_MISSING", "PEER_MISSING",
         "PEER_MISALIGNED", "PEER_STALE", "TRANSPORT_DEGRADED", "OFF_SOURCE", "MISSING_BAR", "WAIT_OVERLAP",
         "WAIT_QUOTE", "LATE_RECEIPT", "GAP", "STALE", "WARMUP"], BOTH, "M1 through H4",
        CASH + "feature_readiness.py", difficulty="Intermediate",
        prerequisites=("data.ohlc", "capture.rotation.v1"),
        summary="A readiness check freezes what was available for a primary symbol and up to three peers.",
        rule="Require active, matching sources, current quotes at most 10 seconds old and complete bars ending "
             "together. The cursor and assessment clock must reach two seconds after the close. FX uses UTC boundaries. "
             "Indian cash bars start on the uninterrupted session grid.",
        example="At 10:02:03, two full M1 bars ending at 10:01 and 10:02 can qualify. A new quote observed at "
                "10:02:01 and a cursor at 10:02:03 satisfy the final closure test if both symbols meet the other checks.",
        near_miss="With a cursor at 10:02:01, the overlap is incomplete. If a requested peer is absent from the plan, "
                  "PEER_MISSING blocks the comparison even if the primary is current.",
        limits="The check withholds features when blocked. A ready result certifies only the requested evidence window.",
        live="Open the saved assessment to compare quote age, receipt lag, available bars and rejection reasons per symbol."),
    "events.delivery.v1": _lesson(
        "Where did the notification go?",
        ["inbox", "desktop", "mobile", "Telegram", "FILTERED", "DISABLED", "QUEUED", "SENDING", "RETRY",
         "DELIVERED", "FAILED", "SUPERSEDED", "MOBILE_UNCERTAIN"], BOTH, "Per event", APP + "event_store.py",
        horizon="Operations",
        summary="The local timeline records an event separately from attempts to notify a desktop or mobile device.",
        rule="Optional channels need consent. Each nonempty filter must match its stage, symbol or severity. "
             "The dispatcher can group identical pending informational notices while retaining every timeline row.",
        example="With desktop enabled for warnings only and mobile off, an informational event reaches the inbox. "
                "Desktop shows FILTERED and mobile shows DISABLED.",
        near_miss="MOBILE_UNCERTAIN means the sender cannot establish delivery. It stops automatic retries to "
                  "avoid sending a possible duplicate.",
        limits="A delivery receipt gives no evidence that a person read the message or that an order executed.",
        live="Compare the event stage with each channel’s delivery state and attempt count in the inbox."),
    "indicator.sma": _lesson(
        "Simple moving average", ["SMA", "mean close", "moving window"], FX, "Selected chart frame",
        APP + "indicators.py", prerequisites=("data.ohlc",),
        summary="Each close in the most recent window contributes equally to the average.",
        rule="Sum the last N closes and divide by N. The first value needs N bars. Each later step drops the oldest close.",
        example="With a period of 3, closes of 100, 101 and 102 average 101. A new close of 106 moves the "
                "window to 101, 102 and 106. The average becomes 103.",
        near_miss="With just 100 and 101 there is no three-bar reading. A shorter average answers a different question.",
        limits="A moving average smooths past values and can trail a sudden change.",
        live="Check the configured period and final confirmed chart close before reading the overlay."),
    "indicator.ema": _lesson(
        "Exponential moving average", ["EMA", "smoothing", "exponential weighting"], FX,
        "Selected chart frame", APP + "indicators.py", prerequisites=("indicator.sma",), difficulty="Intermediate",
        summary="The exponential average gives a new close more influence than each older close.",
        rule="Seed with the mean of the first N closes. Add 2 ÷ (N + 1) times the difference between the new "
             "close and the previous average.",
        example="The first three closes of 100, 101 and 102 seed an EMA of 101. The next close is 106. "
                "Adding half of the five-point change gives 103.5.",
        near_miss="Recomputing the mean of 101, 102 and 106 gives 103. That is the three-bar SMA.",
        limits="A shorter history changes the seed. Compare readings with the same starting point and period.",
        live="Inspect the chart period and price basis before comparing two averages."),
    "indicator.atr": _lesson(
        "Average true range", ["ATR", "Wilder", "volatility", "true range"], FX, "Selected chart frame",
        APP + "indicators.py", prerequisites=("data.ohlc",), difficulty="Intermediate",
        summary="True range measures the movement within a bar and includes gaps from the previous close.",
        rule="Take the largest of high minus low and the two absolute distances from the previous close to "
             "high and low. Start with high minus low. Average the first N ranges. For each new range, "
             "subtract the old average, divide the difference by N and add it to that average.",
        example="With a previous close of 100 and a new high of 105 and low of 103, true range is 5. "
                "A first range of 3 and this range of 5 give a two-bar ATR of 4.",
        near_miss="Using only 105 minus 103 gives 2 and loses the gap from the prior close.",
        limits="The value is in price units. It gives no direction and cannot cap losses.",
        live="Read the ATR pane with its period and the same source bars as the chart."),
    "indicator.fair_value_gap": _lesson(
        "Fair value gap", ["FVG", "bullish gap", "bearish gap", "three-candle imbalance"], FX, "M1 example",
        APP + "fvg.py", prerequisites=("data.ohlc",),
        summary="The first and third candles of a consecutive three-bar sequence can have disjoint wick ranges.",
        rule="For a bullish gap, the third low must exceed the first high. For a bearish gap, the third high "
             "must fall below the first low. Wait for the third completed bar and apply any configured size filters.",
        example="Three bid candles close at 1.0998, 1.1013 and 1.1010. The first high is 1.1000. "
                "The third low is 1.1006. Their difference is 0.0006, or six pips on EURUSD.",
        near_miss="A third low of 1.1000 touches the first high. The strict bullish gap disappears.",
        limits="The geometry shows separation between two ranges. It cannot show that a future retest will occur.",
        live="Check the three source candles and the formation time. A developing third candle can still remove the gap."),
    "indicator.candle_range_theory": _lesson(
        "Candle Range Theory on a higher frame",
        ["CRT", "sweep", "reclaim", "LOW_SWEPT_RECLAIMED", "LOW_SWEEP_CANDIDATE", "BOTH_BOUNDARIES_SWEPT"],
        FX, "M5 against H1", APP + "crt.py", prerequisites=("data.ohlc",), difficulty="Intermediate",
        summary="The baseline tests a later candle against a completed higher-timeframe range.",
        rule="In this baseline, twelve complete M5 bars form an H1 range. A low sweep needs a low below "
             "the range and a close strictly inside on that candle to confirm a reclaim. Apply configured "
             "penetration and reclaim minima.",
        example="The hour spans 1.1000 to 1.1050. The next M5 bar falls to 1.0990, peaks at 1.1020 and "
                "closes at 1.1010. With zero minima the app records LOW_SWEPT_RECLAIMED.",
        near_miss="A close at 1.1000 is only a sweep candidate. Sweeping both sides on one bar is ambiguous.",
        limits="A complete range and reclaim do not determine which price traded first within the bar.",
        live="Inspect the reference frame, number of source bars and sweep status on the CRT study."),
    "strategy.smt": _lesson(
        "SMT divergence between confirmed swings",
        ["SMT", "pivot divergence", "SMT_CANDIDATE", "SMT_CONFIRMED", "SMT_INVALIDATED"], FX, "Paired M1",
        APP + "smt.py", prerequisites=("data.ohlc",), difficulty="Advanced",
        summary="Compare two independently confirmed swing sequences. One instrument can extend its high "
                "while its positively related peer makes a lower high.",
        rule="With two bars on either side, exact time alignment, a tolerance of 0.5 basis points and one "
             "confirmation bar, require opposite changes beyond tolerance and no intervening breach. "
             "Wait one more shared bar after the candidate.",
        example="Two aligned swing highs rise from 15 to 17 while the peer falls from 30 to 28. "
                "When both second pivots become known at minute 9, the result is a candidate. If the peer "
                "holds below 30, confirmation can follow at minute 10.",
        near_miss="At minute 8 only one bar to the right of the new pivots is closed. The comparison is premature.",
        limits="An inverse relationship compares opposite pivot types. A later breach can invalidate a confirmed event.",
        live="Read the candidate and confirmation times separately. The pivot’s own timestamp is earlier than both."),
    "cash.signal.vwap": _lesson(
        "Volume-weighted average price reclaim",
        ["VWAP", "rolling VWAP", "typical price", "volume filter", "BASE_SIGNAL", "SIDE_OR_VWAP"], INDIA,
        "Five M1 references and a signal bar", CASH + "portfolio.py", prerequisites=("data.ohlc",),
        difficulty="Intermediate",
        summary="The cash VWAP rule looks for a fresh crossing of a volume-weighted reference.",
        rule="For each preceding bar, average high, low and close. Weight those prices by volume. A bullish "
             "reclaim needs the previous close at or below the reference and the new close above it, with sufficient volume.",
        example="Typical prices of ₹100, ₹102, ₹101, ₹102 and ₹101 carry 100, 200, 100, 50 and 150 shares. "
                "₹60,750 ÷ 600 gives ₹101.25. The previous close is ₹101.00 and the sixth close is ₹101.50. "
                "Its 150 shares exceed the five-bar average of 120 at a 100% volume threshold.",
        near_miss="Keep the reference unchanged but move the previous close to ₹101.40. Both closes are above "
                  "₹101.25, so the engine reports BASE_SIGNAL.",
        limits="The signal candle stays outside the reference. Later fills require independent price and risk checks.",
        live="Inspect the configured window, volume threshold and decision trace for the six completed minutes."),
    "cash.signal.range": _lesson(
        "Opening range breakout", ["RANGE", "opening range", "OPENING_MISSING"], INDIA, "M1 opening window",
        CASH + "portfolio.py", prerequisites=("cash.signal.vwap",), difficulty="Intermediate",
        summary="The opening range fixes its high and low from the session’s first window.",
        rule="In a bullish evaluation require a close strictly above the opening high. The bearish test requires "
             "a close below the opening low. The rolling volume and VWAP direction checks still apply.",
        example="Five opening minutes span ₹99.80 to ₹104.00. With sufficient volume and a bullish VWAP "
                "direction, a close of ₹104.05 clears the opening high.",
        near_miss="A wick at ₹104.10 with a close at ₹104.00 leaves the breakout unconfirmed.",
        limits="When the opening time is supplied, a late recording cannot substitute its own first five minutes.",
        live="Compare the first reference timestamp with the venue opening time and inspect the close."),
    "cash.signal.trend": _lesson(
        "Trend confirmation with two averages", ["TREND", "fast mean", "slow mean"], INDIA, "M1",
        CASH + "portfolio.py", prerequisites=("cash.signal.vwap",), difficulty="Intermediate",
        summary="The trend rule compares recent closes with a longer reference and asks whether the latest close agrees.",
        rule="For the bullish variant the last five reference closes must average above the full window mean. "
             "The new close must exceed its predecessor. The volume and VWAP direction filters apply first.",
        example="One close at ₹100 followed by five at ₹106 gives a six-bar mean of ₹105 and a fast mean "
                "of ₹106. A new close at ₹107 satisfies the rising-close test.",
        near_miss="With a five-bar window the fast and full means are identical. The strict comparison cannot pass.",
        limits="One high closing price can move both means. A trend classification supplies no exit price.",
        live="Compare the two reference means before including the latest close in a new window."),
    "cash.structure.pattern.crt": _lesson(
        "Cash CRT against the preceding candle", ["CRT", "cash reclaim", "previous range"], INDIA,
        "Session-aligned groups", CASH + "structure.py", prerequisites=("data.ohlc",), difficulty="Intermediate",
        summary="The cash structure filter compares adjacent completed groups on the selected frame.",
        rule="For the bullish variant, dip below the previous low, stay at or below the previous high and "
             "close strictly inside that group’s range.",
        example="The preceding minute spans ₹100 to ₹103. A new range of ₹99 to ₹102 with a ₹101 close "
                "passes this bullish structure check.",
        near_miss="A high of ₹104 also crosses the opposite boundary, so this filter fails.",
        limits="This variant uses the immediately preceding group even when a longer history is required for warm-up.",
        live="Check the cash structure settings and the completed group just before the tested group."),
    "cash.structure.pattern.fvg": _lesson(
        "Fair value gap in Indian cash markets", ["FVG", "cash imbalance"], INDIA, "Session-aligned groups",
        CASH + "structure.py", prerequisites=("data.ohlc",),
        summary="This filter tests the outer ranges of three completed cash-market groups.",
        rule="For a bullish comparison, the newest low must exceed the high two groups back. Reverse the "
             "inequality and price sides for a bearish comparison.",
        example="The first high is ₹100, the middle group reaches ₹102 and the newest low is ₹101. "
                "The bullish condition passes by ₹1.",
        near_miss="If the newest low also reaches ₹100, the outer ranges touch and the condition fails.",
        limits="The cash check returns a condition. Tracking later mitigation belongs to the separate FX gap study.",
        live="Use the selected grouping interval and check for complete source minutes before comparing wicks."),
    "cash.structure.pattern.smt": _lesson(
        "Cash SMT with a comparison symbol", ["SMT", "peer range", "paired sweep"], INDIA,
        "Matched cash intervals", CASH + "structure.py", prerequisites=("data.ohlc",), difficulty="Intermediate",
        summary="The cash filter asks whether one symbol swept an extreme while the other held its own range.",
        rule="For the bullish variant, breach the primary lookback low and close inside the prior range. "
             "The aligned comparison low must stay at or above its own lookback low.",
        example="The primary dips to ₹99 below a ₹100–₹103 range and closes at ₹101. Its peer reaches "
                "₹200, equal to its prior low. The comparison holds.",
        near_miss="A simultaneous peer low of ₹199 fails the comparison. A missing peer leaves it unassessable.",
        limits="The comparison uses aligned ranges. The FX swing detector has separate pivot and confirmation settings.",
        live="Check both symbols, their interval start times and the comparison gate in the cash trace."),
    "trade.rr": _lesson(
        "Reward per unit of risk after costs", ["R:R", "risk reward", "effective reward", "planned multiple"],
        BOTH, "Per proposal", APP + "paper_budget.py", prerequisites=("data.spread",), difficulty="Intermediate",
        summary="Compare a proposed gain after costs with the loss at the proposed stop after costs.",
        rule="For a long, start with the executable ask and use bid exits. Deduct remaining costs from the gain "
             "and add them to the loss. Test the exact amounts before rounding the displayed ratio.",
        example="EURUSD entry 1.1004, stop 1.0994 and target 1.1026 give 10 pips of risk and 22 of reward. "
                "One extra pip on either outcome gives 21 ÷ 11 ≈ 1.91. That fails a 2.0 minimum.",
        near_miss="At a target of 1.1028 the same calculation gives 23 ÷ 11 ≈ 2.09. Only the reward check passes.",
        limits="The spread is already in these price sides. Counting it again overstates costs. Realized losses can exceed plans.",
        live="Compare planned and effective reward on the same paper receipt and check the configured minimum."),
    "paper.reservations.v1": _lesson(
        "Paper reservations and shared risk limits",
        ["paper trading", "reservation", "AFTER_COST_RR", "CAPITAL_LIMIT", "RISK_LIMIT", "ORDER_RISK_LIMIT",
         "POSITION_LIMIT", "DAILY_LOSS_LIMIT", "DRAWDOWN_LIMIT", "UNSETTLED_BALANCE", "UNSETTLED",
         "SAME_BATCH", "PARTIAL_ENTRY", "EXIT_REJECTED", "UNPRICED"], BOTH, "Per paper command",
        APP + "paper_budget.py", prerequisites=("trade.rr",), difficulty="Intermediate",
        summary="A reservation holds simulated capital and risk for a pending proposal so another symbol cannot "
                "use the same capacity.",
        rule="Check the minimum reward after costs, then include pending quantities and open lots in the portfolio "
             "limits. Indian cash requires full capital. A separate eligible later quote is needed for a fill.",
        example="With ₹1,000 simulated cash, a pending ₹600 cash position leaves ₹400 before fees. A second "
                "₹450 request brings the total to ₹1,050 and fails CAPITAL_LIMIT even if each request fits alone.",
        near_miss="Enough cash cannot fix AFTER_COST_RR. A gain of ₹21 for ₹11 at risk falls below a 2.0 minimum.",
        limits="A reservation can expire or be rejected. The paper ledger cannot send a broker order.",
        live="Follow the paper receipt and its rejection code. Compare held capital and risk with the account limits."),
    "trade.partial": _lesson(
        "Partial exits and one closed episode", ["partial sale", "FIFO", "remaining quantity", "CLOSED"], BOTH,
        "Entry through final exit", APP + "paper_pool_ledger.py", prerequisites=("paper.reservations.v1",),
        summary="Each partial sale reduces exposure. The paper ledger records the completed episode when "
                "the remaining position reaches zero.",
        rule="Match reductions to the oldest open lots first. Sum realized price differences times quantities "
             "and subtract the actual charges once.",
        example="Ten shares at ₹101.60 close in two groups. Five at ₹102.60 return ₹5 gross. Five at ₹103.80 "
                "return ₹11 gross. Subtract ₹0.50 total illustrative costs to get ₹15.50 net.",
        near_miss="After the first sale five shares remain exposed. Counting two separate winning trades would "
                  "double the number of completed episodes.",
        limits="The flat charge is an exercise assumption. This arithmetic alone cannot establish a daily win lock.",
        live="Track remaining quantity after each fill and check the episode net after the final reduction."),
    "guard.portfolio_risk.spread_cap_exceeded": _lesson(
        "When the spread exceeds the cap", ["spread cap exceeded", "spread_points", "stop inside effective spread"],
        FX, "Sizing check", APP + "portfolio_risk.py", prerequisites=("data.spread",),
        summary="The FX sizing routine rejects a book that is wider than the configured point limit.",
        rule="Reject when ask minus bid is greater than the cap. Separately require stop distance greater "
             "than spread plus the slippage allowance.",
        example="At a bid of 110040 points and ask of 110053, the spread is 13 points. A 12-point cap "
                "rejects the proposal before position sizing.",
        near_miss="An ask of 110052 meets the cap. A 14-point stop with two points of slippage still fails "
                  "because 12 + 2 equals the stop distance.",
        limits="A point is one price increment here. On a five-decimal EURUSD quote ten points equal a pip.",
        live="Use the quote and point settings from the FX sizing rejection. A later narrower spread belongs to a new check."),
    "outcome.markets.forward.no_book": _lesson(
        "Why the cash forward check reports no book", ["NO_BOOK", "observed quote", "crossed market"],
        INDIA, "Per observation", CASH + "forward.py", prerequisites=("data.spread",),
        summary="The forward engine needs an observed quote with a last price and usable bid and ask.",
        rule="Require observed quality, a last price and a positive bid no greater than the ask. Check the "
             "session, quote age, arrival minute and ordering separately.",
        example="A last price of ₹101.50 and bid of ₹101.45 arrive without an ask. The forward check returns NO_BOOK.",
        near_miss="An ask of ₹101.40 is still below the bid. At ₹101.55 the book check passes if quality "
                  "and last price are present.",
        limits="The last traded price cannot substitute for a missing offer. Book validity alone says nothing about depth.",
        live="Inspect the original observed quote and its rejection code before reviewing a later update."),
    "outcome.markets.portfolio.gate_data_missing": _lesson(
        "When a cash filter lacks evidence", ["GATE_DATA_MISSING", "INSUFFICIENT_DATA", "STRUCTURE"],
        INDIA, "Closed cash bars", CASH + "portfolio.py", prerequisites=("cash.signal.vwap", "cash.structure.pattern.smt"),
        difficulty="Intermediate",
        summary="A price setup can pass its base rule while the app lacks enough evidence to test a required condition.",
        rule="In the current cash evaluator, any evaluated structure check with unavailable data blocks "
             "the signal. A condition with complete evidence can instead evaluate to false.",
        example="A six-minute VWAP reclaim passes, but the required SMT comparison series is absent. "
                "The trace records GATE_DATA_MISSING and returns no direction.",
        near_miss="Supply aligned bars showing that both symbols swept their lows. The bullish SMT filter "
                  "now evaluates to false, so the failed required condition reports STRUCTURE.",
        limits="An unavailable comparison cannot count as a negative observation when evaluating a strategy.",
        live="Compare the gate trace, peer name, interval and source coverage at the decision time."),
    "invest.revisions.v1": _lesson(
        "What was known about the company?", ["filing date", "amendment", "FILING_AVAILABLE", "FILING_REVISED",
        "CORPORATE_ACTION", "LISTING_UPDATED", "MEMBERSHIP_UPDATED", "SECTOR_UPDATED", "history cursor"],
        INDIA, "Publication and receipt times", CASH + "company_history.py", horizon="Investing",
        prerequisites=("instrument.mapping.v1",), difficulty="Intermediate",
        summary="The reporting period, public release and local receipt answer different questions. "
                "A historical review needs the version available at its cutoff.",
        rule="An amendment replaces the current version of the same evidence key. Use the issuer, effective "
             "day, cutoff and saved history cursor to reproduce an earlier view, even for receipts in the same millisecond.",
        example="A March filing appears on 10 May at 09:00 IST and arrives locally at 09:05. At 09:03 it is "
                "unavailable. A 12 May correction changes the latest view while the saved 10 May view keeps the original.",
        near_miss="Using the March period end as the release date would introduce evidence weeks too early.",
        limits="A permitted local import records the operator’s source declaration. The app does not verify the external filing.",
        live="Inspect the dated company history and replacement chain. This is an offline evidence review."),
    "invest.split": _lesson(
        "How a stock split changes units", ["split", "stock split", "ex-date", "adjusted price"], INDIA,
        "Corporate action date", CASH + "company_evidence.py", horizon="Investing",
        prerequisites=("invest.revisions.v1",),
        summary="A split changes the share count and the unit used to quote a price.",
        rule="For a two-for-one split, double share count and halve comparable per-share figures, assuming "
             "no price movement. Match the action to the correct ISIN and ex-date.",
        example="Ten shares at ₹400 total ₹4,000. Twenty shares at ₹200 still total ₹4,000. Comparable "
                "earnings per share move from ₹20 to ₹10.",
        near_miss="Applying the same split a second time would show 40 shares even though there was only one action.",
        limits="This exercise illustrates units. Recording a corporate action cannot change a real holding.",
        live="Review the original and new unit counts on the imported action. The calculation uses hypothetical shares."),
    "invest.pe": _lesson(
        "Price to earnings on comparable units", ["P/E", "PE ratio", "earnings per share", "EPS"], INDIA,
        "Annual earnings example", "scripts/journal_examples.py", horizon="Investing", prerequisites=("invest.split",),
        summary="The price-to-earnings ratio expresses the price as a multiple of earnings per share.",
        rule="Divide a dated price by available positive annual earnings per share on the same split basis. "
             "Keep reporting scope and currency consistent.",
        example="₹400 ÷ ₹20 gives 20 times annual earnings. After a two-for-one split, ₹200 ÷ ₹10 still gives 20.",
        near_miss="Mixing the new ₹200 price with old ₹20 earnings gives a misleading multiple of 10.",
        limits="Zero earnings make division undefined. A single multiple cannot establish investment quality.",
        live="Synthetic arithmetic only. The current filing schema does not supply a verified earnings-per-share series."),
    "agent.abstain": _lesson(
        "When no proposal qualifies", ["abstain", "wait", "no eligible trade", "missed winner", "avoided loss"],
        BOTH, "One decision cutoff", "scripts/journal_examples.py", prerequisites=("paper.reservations.v1",),
        difficulty="Intermediate", horizon="Research",
        summary="Abstaining preserves the reasons for rejecting every candidate at the decision time.",
        rule="In this teaching case, test each candidate against all required checks before comparing outcomes. "
             "Keep later prices hidden until the initial choice has been recorded.",
        example="Proposal A falls below the minimum reward after costs. B lacks confirmation. C exceeds a "
                "portfolio limit. With zero eligible proposals, the result is to wait.",
        near_miss="A later rally alone cannot establish a missed winner. Without an executable simulated entry "
                  "the alternative outcome remains unknown.",
        limits="The same discipline applies to an apparent avoided loss. Neither branch automatically changes a rule.",
        live="This is a synthetic selection exercise. It does not establish that an autonomous agent is active."),
}
