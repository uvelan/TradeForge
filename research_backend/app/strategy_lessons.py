"""Reviewed, offline strategy exercises. Unknown variants stay uncovered.

A case gives the unit, the tested rule, a concrete input, the expected answer,
a plausible alternative and the change that would alter the result. No stored
strategy, quote or account is opened by this module.
"""
from copy import deepcopy

from .method_lessons import LESSONS, _lesson

# Grouped by the contract that interprets the units. Similar fields in different
# engines are intentionally separate (e.g. cents, rupees and quote currency).
_CASES = {
    "risk.capital_cents": ("USD cents", "Set the paper book’s starting cash in cents.",
        "Enter 100,000 cents.", "$1,000", "$100,000", "Entering 1,000 cents falls below the $100 minimum."),
    "risk.trade_bps": ("basis points", "Multiply current equity by the trade budget in ten-thousandths and round down to cents.",
        "$1,000 equity and a 50 bp limit before other caps.", "$5 maximum", "$50 maximum", "If only $3 remains in the daily budget, the trade cannot use all $5."),
    "risk.portfolio_bps": ("basis points", "Deduct existing open risk from the shared equity allowance.",
        "$2,000 equity, 200 bp cap and $15 already at risk.", "$25 left", "$40 left", "With $40 already at risk this allowance has no room."),
    "risk.daily_bps": ("basis points", "Use day-opening equity as the reference and subtract the current loss and open risk.",
        "Open at $1,000 with 100 bp allowed, $6 lost and $1 open risk.", "$3 left", "$4 left", "At $9 lost and $1 open risk, no daily capacity remains."),
    "risk.drawdown_bps": ("basis points", "Measure the decline from peak equity before allowing more risk.",
        "$1,200 peak, $1,150 now, 500 bp cap and no open risk.", "$10 left", "$60 left", "At $1,140 the full $60 decline is used."),
    "risk.leverage": ("ratio", "Divide notional by leverage and round margin up to cents.",
        "1,000 base units priced at 1.10000 with 10× leverage.", "$110 margin", "$11 margin", "At 5× the same exposure requires $220."),
    "risk.spread_points": ("0.00001 USD", "Subtract bid from ask and compare with the inclusive spread cap.",
        "Bid 1.10000, ask 1.10012 and a cap of 12 points.", "Within cap", "Too wide", "An ask of 1.10013 creates a 13-point spread and fails."),
    "risk.slippage_points": ("0.00001 USD", "Apply the adverse allowance to the executable quote on a market fill.",
        "A buy at ask 1.10010 with 3 points of slippage.", "1.10013", "1.10007", "A buy limit of 1.10011 caps that simulated entry at 1.10011."),
    "risk.fee_cents_per_lot": ("USD cents per 100,000 units", "Prorate a one-side fee by quantity and round up each charge.",
        "A 251-cent lot fee on 1,000 units.", "3 cents", "2 cents", "Opening and closing this quantity costs 6 cents in total."),
    "order.symbol": ("instrument", "Match the paper order to one of the two supported USD-quoted pairs.",
        "An EURUSD order in a session containing only GBPUSD.", "Outside the session", "Use the GBPUSD quote", "Including EURUSD allows its own quotes to be checked."),
    "order.kind": ("entry type", "Choose whether a paper order needs a price threshold.",
        "A threshold of 110000 accompanies the order.", "Limit or stop", "Market", "A market order requires the price field to be empty."),
    "order.kind.market": ("quote", "A market request uses a subsequent executable quote and takes no threshold.",
        "Submit a buy with no price and receive bid 110000, ask 110010, zero slippage.", "110010", "110000", "A supplied market price fails validation."),
    "order.kind.limit": ("points", "A resting buy limit needs an ask at or below the requested price.",
        "Limit 110000, bid 109998 and ask 110001.", "Still waiting", "Filled on bid", "An ask of 110000 meets the entry test."),
    "order.kind.stop": ("points", "A buy stop activates when the executable ask reaches or exceeds its threshold.",
        "Buy stop at 110020 with ask 110023 and no slippage.", "110023", "110020 guaranteed", "An ask of 110019 is still below the trigger."),
    "order.price": ("0.00001 USD", "Represent a pending threshold as a positive integer count of price points.",
        "A threshold of 1.10250.", "110250 points", "11025 points", "An integer price of zero is invalid."),
    "order.side": ("direction", "The side sets both the executable entry quote and the direction of gain.",
        "A long position gains when the exit bid rises above entry.", "BUY", "SELL", "For a short the exit ask must fall below entry for a gross gain."),
    "order.stop_points": ("points", "For a buy subtract the protective distance from the fill.",
        "Buy at 110020 with a 100-point stop.", "109920", "110120", "A stop distance equal to spread plus slippage fails sizing."),
    "order.target_points": ("points", "Add the target distance for buys and subtract it for sells.",
        "Sell at 110020 with a 200-point target.", "109820", "110220", "The same distance on a buy sets 110220."),
    "order.expiry_seconds": ("seconds", "Give a pending entry a finite lifetime.",
        "A pending order lasts 90 seconds after 10:00:00.", "10:01:30", "10:01:00", "Zero seconds fails the required positive lifetime."),
    "order.break_even_points": ("points", "A qualifying gain can move the protective stop to entry without widening a tighter stop.",
        "Long at 110000 with a lower stop and a 40-point trigger. Bid reaches 110040.", "Stop at 110000", "Stop at 110040", "At 110039 the move is too small. Costs can still leave a loss at entry."),
    "order.trailing_points": ("points", "Once profitable, trail the best executable price by a fixed distance.",
        "Long with best bid 110120, old stop 110000 and trail 50.", "110070", "110170", "A later fall in bid cannot move this stop lower."),
    "order.partial_points": ("points", "Place the partial threshold strictly before the target and specify its share.",
        "Target 100, partial at 50 and share 5,000 bp.", "Valid pair", "Missing threshold", "Moving the partial trigger to 100 makes the order invalid."),
    "order.partial_bps": ("basis points", "Take a fraction of the original size, rounded down to 1,000-unit steps.",
        "An initial 5,000 units and a 50% partial at its trigger.", "2,000 units", "2,500 units", "With 6,000 initial units half is exactly 3,000."),
    "order.time_seconds": ("seconds", "Measure a timed exit from the entry fill.",
        "Filled at 10:01:00 with a 120-second timer and no intervening exit.", "Due from 10:03:00", "Due from 10:02:00", "A zero timer disables this exit. A due exit still needs a quote."),
    "command.action": ("paper command", "Each operation permits only its own payload fields.",
        "An operation with seconds set to 15 and no order details.", "ADVANCE", "PAUSE", "PAUSE rejects a seconds field."),
    "command.action.order": ("paper command", "Submit a complete simulated order as the command payload.",
        "ORDER includes a validated order with no existing order ID.", "Correct shape", "Requires order ID", "A bare ORDER has no instrument or entry terms and fails."),
    "command.action.cancel": ("paper command", "Cancel a pending order by its existing ID.",
        "The ID references an unfilled entry.", "Cancel the pending entry", "Reduce an open position", "Once filled, the position requires EXIT instead."),
    "command.action.exit": ("paper command", "Request a reduction of an open position on a subsequent quote.",
        "Exit 1,000 from a 3,000-unit position after the request executes.", "2,000 remain", "Nothing remains", "An exit request larger than the position fails."),
    "command.action.tighten": ("points", "Move at least one protective level inward, keeping the quote strictly between them.",
        "A long has stop 109900, bid 110000, target 110200. Raise the stop to 109950.", "Tighter", "Wider", "Moving the stop to 110000 would touch the bid and fails."),
    "command.action.advance": ("seconds", "Step the replay clock by one to sixty seconds.",
        "Advance 45 seconds from 12:00:30.", "12:01:15", "12:01:45", "A 61-second step exceeds one command’s limit."),
    "command.action.run": ("replay state", "Resume replay processing when the book is free to run.",
        "RUN on a paused session without a halt.", "Running", "Liquidating", "With a halt pending, processing resumes in liquidation."),
    "command.action.pause": ("replay state", "Pause replay processing and retain the book.",
        "Pause with an open simulated position.", "Position remains", "Position closes", "A halt requests liquidation instead."),
    "command.action.halt": ("replay state", "Request an operator halt so the engine can unwind the book.",
        "A halt is issued while an open trade lacks a new quote.", "Wait for an executable exit", "Invent the closing price", "Pausing alone does not request liquidation."),
    "command.action.retry": ("replay state", "Resume interrupted processing while preserving a pending halt.",
        "Retry a halted book that still needs an exit.", "Liquidating", "Fresh trading session", "With no halt outstanding, retry returns the engine to running."),
    "command.command_id": ("characters", "Use a stable request key with letters, numbers, hyphens or underscores.",
        "A synthetic request has ID trial_run_01.", "Valid length", "Too short", "trial_run_1 has eleven characters and fails."),
    "command.revision": ("version", "Compare the change request with the current paper revision.",
        "The view shows revision 4 and the book has advanced to 5.", "Refresh first", "Overwrite revision 5", "A new command built on revision 5 matches that snapshot."),
    "command.order": ("payload", "Supply a full order only for an ORDER command.",
        "A new order accompanies a cancellation request.", "Reject the payload", "Submit both", "A cancellation needs the pending ID alone."),
    "command.order_id": ("reference", "Address the existing order or position for cancellation, exit or protection.",
        "A request asks to exit without a reference.", "Missing ID", "Exit every position", "The matching open order ID identifies the intended position."),
    "command.protection": ("points", "TIGHTEN requires both a positive stop and a positive target.",
        "A request supplies a stop of 109900 only.", "Missing target", "Implicit target", "Adding the current target permits a check of the proposed stop."),
    "command.quantity": ("base units", "An explicit manual exit uses whole 1,000-unit steps.",
        "A partial exit asks for 1,500 units.", "Off grid", "Round up", "2,000 is on the grid if enough units remain."),
    "command.seconds": ("seconds", "Only ADVANCE accepts elapsed seconds.",
        "A replay step requests 60 seconds.", "Allowed", "Too large", "With no seconds the advance is incomplete."),
    "management.initial_stop": ("pips", "A fixed-pip stop defines the initial price risk.",
        "A long at 1.1000 uses ten pips of 0.0001 each.", "1.0990", "1.0900", "A zero distance fails the stop schema."),
    "management.target": ("risk multiples", "Multiply initial risk by the reward multiple to set the planned distance.",
        "Twelve pips of risk with a 2.5R target.", "30 pips", "25 pips", "At 2R the target distance is 24 pips before costs."),
    "management.break_even_at_r": ("risk multiples", "Use the configured initial-risk multiple as the break-even trigger.",
        "An initial distance of ten pips and a 1.5R trigger.", "15 pips", "10 pips", "A 14-pip move has not reached this threshold."),
    "management.partial_exit": ("percent", "Set a positive trigger in R and a fraction strictly below 100%.",
        "A 25% exit on 4,000 units at 1R, before quantity constraints.", "1,000 units", "3,000 units", "A 100% fraction is a full exit and fails this schema."),
    "management.time_exit": ("time bound", "An eligible-bar timer needs its own timeframe. Elapsed seconds omit it.",
        "Count three eligible M5 bars with no gaps.", "15 minutes", "3 minutes", "Omitting M5 leaves an eligible-bar timer invalid."),
    "management.trailing_pips": ("pips", "Express the protective offset as a positive pip distance.",
        "A five-pip offset from a long-side reference of 1.1020 at 0.0001 per pip.", "1.1015", "1.10195", "Five price points on a five-decimal quote are only half a pip."),
    "policy.account_risk_pct": ("percent", "Set the requested per-trade account risk as a percentage.",
        "1% of a 10,000-unit account.", "100 units", "1,000 units", "An input of 2.1% exceeds this schema’s 2% ceiling."),
    "policy.max_session_loss_pct": ("percent", "Translate a session loss ceiling into a budget against the session basis.",
        "3% on a starting basis of 2,000.", "60 units", "6 units", "After 50 units of loss only 10 remain before other reservations."),
    "policy.max_simultaneous_exposure_pct": ("percent", "Limit the combined risk assigned to simultaneous exposure.",
        "A 4% allowance on 5,000 with 120 already reserved.", "80 left", "200 left", "At 200 reserved the allowance is exhausted."),
    "policy.min_reward_risk": ("reward per risk", "Divide planned reward by planned risk to compare against the minimum.",
        "Reward 30, risk 20 and a 1.5 floor.", "Meets 1.5", "Below 1.5", "Reward 29 gives only 1.45 before fees."),
    "policy.instrument_limits": ("role limits", "Assign percentage limits separately to primary and comparison roles.",
        "PRIMARY has 1% on a 5,000 basis, while COMPARISON has 0.5%.", "Primary allowance 50", "Primary allowance 25", "A third role exceeds the two-entry schema."),
}

_CASES.update({
    "daily.account": ("settlement", "Select the currency treatment used for daily sizing and settlement.",
        "A daily Indian share series is quoted in INR.", "Quote currency", "USD-base conversion", "USD mode requires an FX symbol beginning with USD."),
    "daily.account.quote": ("quote currency", "Carry cash and profit in the instrument’s quote currency.",
        "Ten Indian shares bought at ₹100 and sold at ₹103 without costs.", "₹30 gain", "₹3 gain", "An exit at ₹99 gives a ₹10 loss."),
    "daily.account.usd": ("USD", "For USD-base FX convert the entry unit cost at the opening rate.",
        "USDJPY opens at 150 with zero friction. Divide 150 by 150.", "$1 per base unit", "$150 per base unit", "EURUSD is outside this USD-base conversion mode."),
    "daily.allocation": ("percent", "Apply the allocation to available cash before costs and lot rounding.",
        "Cash 8,000 with allocation 25%.", "2,000 budget", "200 budget", "A 0% allocation falls outside the allowed interval."),
    "daily.capital": ("account currency", "Use initial capital as the denominator of the final net return.",
        "Initial cash 100,000 and final cash 102,000.", "2% gain", "20% gain", "A final 99,000 represents a 1% loss."),
    "daily.fast": ("daily bars", "Use the shorter period for the fast average or the breakout exit low.",
        "A three-day SMA sees closes of 99, 100 and 104.", "101", "100", "A fast period equal to the slow period is invalid."),
    "daily.slow": ("daily bars", "The slow period controls the longer mean or prior breakout range.",
        "With slow set to 30, an SMA study has 29 closes.", "Still warming up", "Mean ready", "At close 30 the first SMA comparison becomes available."),
    "daily.method": ("daily decision", "Choose average comparison or range breakout for a long-or-flat simulation.",
        "The rule compares the last ten closes with the last thirty by their means.", "SMA", "Breakout", "A breakout compares the latest close with earlier highs when flat."),
    "daily.method.sma": ("daily closes", "Compare fast and slow means after the close for the next open.",
        "Fast 2, slow 3 and closes 98, 100, 102.", "Active, 101 exceeds 100", "Flat, averages equal", "Three closes at 100 give equal means and a flat signal."),
    "daily.method.breakout": ("daily prices", "From flat, require a close above the prior slow high. Stay active until a close below the prior fast low.",
        "The prior slow high is 105 and today closes at 106.", "Active next open", "Enter at today’s close", "A close at 105 does not break out."),
    "daily.minimum": ("account currency", "Charge the greater of the minimum and the proportional base fee.",
        "Trade value 1,000, fee 5 bp and minimum 2.", "2 charged", "0.50 charged", "At 10,000 the 5-unit fee exceeds the minimum."),
    "daily.lot": ("units", "Round affordable purchases down to a multiple of the lot size.",
        "A budget buys 27 units after fees, lot size 10.", "20 units", "30 units", "A budget for nine units buys no full lot."),
    "daily.fee_bps": ("basis points", "Apply the fee to each side’s traded value.",
        "A 10,000 entry at 5 bp and no minimum.", "5 at entry", "50 at entry", "Closing for another 10,000 adds another 5."),
    "daily.sell_bps": ("basis points", "Add the sell surcharge to the ordinary exit fee.",
        "Exit value 20,000 and extra sell cost 3 bp.", "6 extra", "60 extra", "A purchase incurs no sell surcharge."),
    "daily.spread_bps": ("basis points", "Apply half the quoted spread adversely on each side.",
        "Open 100 with 10 bp spread and no slippage.", "Buy at 100.05", "Buy at 100.10", "Selling at the same raw price gives 99.95."),
    "daily.slippage_bps": ("basis points", "Add slippage to half the spread for the entry friction.",
        "Open 100 with 5 bp slippage and 10 bp spread.", "Buy at 100.10", "Buy at 100.15", "Zero spread leaves only 0.05 of slippage."),
    "daily.financing_bps": ("annual basis points", "Charge overnight carry for calendar days using a 365-day year.",
        "Quote exposure 10,000, rate 365 bp and three nights.", "3 in carry", "1 in carry", "One night on the same balance costs 1."),
    "cash.screen_id": ("saved screen revision", "Apply the pinned stock screen to evidence received by the historical session open.",
        "A screen requires debt to equity below 1. At the open it was 1.2. A correction to 0.8 arrived at noon.",
        "Exclude the stock", "Use the noon correction", "A ratio of 0.8 already known at the open would pass this filter."),
    "cash.capital": ("INR", "Starting cash is entered in rupees and stored in paise.",
        "The simulated account starts at ₹10,000.", "1,000,000 paise", "10,000 paise", "₹999 falls below the permitted opening capital."),
    "cash.daily_loss": ("basis points", "The daily allowance starts from initial capital, with losses and open risk consuming capacity.",
        "₹10,000 initially and 200 bp allowed.", "₹200", "₹20", "A ₹150 loss leaves at most ₹50 before open risk."),
    "cash.risk": ("basis points", "Compute the trade allowance from current cash in paise, rounding down.",
        "Cash ₹10,000, rule 50 bp and daily capacity above this amount.", "₹50", "₹500", "If only ₹30 remains in the daily budget that cap takes precedence."),
    "cash.slots": ("positions", "Limit simultaneous positions and divide cash by the slot count before further checks.",
        "Four slots share ₹20,000 equally.", "₹5,000 per slot", "₹20,000 per slot", "A fifth position cannot enter even if some cash remains."),
    "cash.stop": ("basis points", "Round the stop distance upward to a whole paise amount.",
        "Entry 10,001 paise, stop 100 bp.", "101 paise", "100 paise", "At exactly 10,000 paise the distance is 100 paise."),
    "cash.reward": ("risk multiples", "Build the gross target from the rounded stop distance and reward multiplier.",
        "A long entry at ₹100, ₹1 stop distance and 2R target.", "₹102", "₹101", "With fees a target exit can realize less than 2R net."),
    "cash.slip": ("paise per share", "Move entry and exit against the position by the configured amount.",
        "Buy at a raw ₹100 and sell at a raw ₹101 with 5 paise on each leg.", "₹0.90 before fees", "₹0.95 before fees", "With zero slippage that gross gain is ₹1."),
    "cash.partial": ("shares", "If still open at one risk unit of favorable movement, reduce by half rounded down once.",
        "Five shares reach 1R while the 2R target and stop remain untouched.", "Exit two shares", "Exit three shares", "One share cannot be split by this rule."),
    "cash.trailing": ("paise", "After a surviving bar, trail the favorable extreme by the original distance without loosening.",
        "Long stop 9,900, bar high 10,150 and distance 100.", "New stop 10,050", "New stop 10,150", "A later lower high cannot undo this tightening."),
    "cash.depth": ("displayed shares", "Restrict the forward simulation to displayed capacity on the executable side.",
        "Visible quantity 25, no queue and a desired size of 40.", "At most 25 shares", "All 40 shares", "The minute-only backtest rejects depth mode."),
    "cash.queue_ahead": ("shares", "Subtract assumed earlier demand from displayed size, flooring at zero.",
        "Displayed size 60, queue ahead 25.", "35 available", "85 available", "Queue 70 leaves zero. A positive queue requires depth mode."),
    "cash.latency_ms": ("milliseconds", "Delay forward eligibility after the signal and require a newer observation and receipt.",
        "Signal at 1,000 ms, latency 250 ms, next quote stamped 1,200 ms.", "Too early", "Eligible", "A quote stamped and received at 1,250 ms meets this timing test."),
    "cash.manual_paper": ("forward mode", "Manual paper mode skips automatic rule evaluation on a new complete minute.",
        "A completed candle would qualify while manual paper is on.", "No automatic entry", "Automatic entry", "Turning manual mode off allows evaluation on a later eligible close."),
    "cash.sector_limit_bps": ("basis points", "Limit sector entry value against initial capital after deducting reserved sector value.",
        "₹100,000 initial, 2,000 bp sector cap and ₹15,000 already in that sector.", "₹5,000 room", "₹20,000 room", "At ₹20,000 reserved, the sector has no capacity."),
    "cash.sectors": ("classification", "Group instruments by their supplied sector for the exposure check.",
        "Two symbols both mapped to Banks reserve ₹3,000 and ₹4,000.", "₹7,000 in Banks", "₹4,000 in Banks", "A missing mapping blocks a required sector check."),
    "cash.tariffs": ("venue and date", "Select exactly one supplied tariff covering the venue and day.",
        "An NSE tariff covers 1–31 March and the trade is on 31 March.", "In range", "Already expired", "Two overlapping matching tariffs make the selection ambiguous."),
    "cash.window": ("M1 bars", "Require a contiguous reference window before the signal candle.",
        "Window five and five completed minutes total.", "Still warming up", "Five references plus signal", "The sixth consecutive minute allows evaluation."),
    "cash.volume_pct": ("percent", "Require signal volume at least the specified percentage of the reference mean.",
        "Reference mean 120 shares and threshold 125%.", "150 shares required", "125 shares required", "149 shares would fail the volume gate."),
    "cash.side": ("direction", "Compare the signal close with the preceding volume-weighted reference to determine direction.",
        "Close ₹101 versus VWAP ₹100.", "Buy direction", "Sell direction", "A close of ₹100 has no direction."),
    "cash.signal": ("M1 signal", "Choose opening range, rolling VWAP crossing or trend confirmation after direction and volume checks.",
        "The test compares the close with the high of the first five minutes.", "RANGE", "TREND", "Only crossing the rolling weighted average is insufficient for RANGE."),
    "cash.signal.vwap": ("INR", "Check the previous close before counting a crossing.",
        "VWAP ₹101.25, previous close ₹101, new close ₹101.50 and sufficient volume.", "Fresh upward crossing", "Both closes above", "The prior close is below the weighted reference."),
    "cash.signal.range": ("INR", "Compare the close with the opening high.",
        "Opening high ₹104, close ₹104.05 and other gates passed.", "Clears by ₹0.05", "Only touches", "A close on the high would fail."),
    "cash.signal.trend": ("INR", "Check the fast mean against the full mean.",
        "Reference closes ₹100 then five at ₹106. The next close rises to ₹107.", "Fast mean ₹106", "Fast mean ₹105", "The full six-bar mean is ₹105."),
    "cash.filters": ("conditions", "Every numeric filter must pass its own comparison.",
        "Volume passes but the required return test fails.", "Reject the signal", "Accept on volume alone", "Removing the failing test leaves only the volume condition."),
    "cash.filter.field": ("feature", "Pick the measured quantity before applying its operator and threshold.",
        "Compare high minus low with the current close.", "Range in bp", "Return in bp", "Return starts from the earliest reference close."),
    "cash.filter.field.return_bps": ("basis points", "Divide movement since the first reference close by that starting close.",
        "The reference starts at ₹100 and the new close is ₹102.", "200 bp", "2 bp", "A drop to ₹98 gives −200 bp."),
    "cash.filter.field.range_bps": ("basis points", "Divide the signal candle’s high-low range by its close.",
        "High ₹101, low ₹99 and close ₹100.", "200 bp", "100 bp", "A high of ₹100 would halve this range."),
    "cash.filter.field.distance_vwap_bps": ("basis points", "Measure the signed difference from rolling VWAP relative to VWAP.",
        "VWAP ₹100, close ₹99.50.", "−50 bp", "+50 bp", "A close of ₹100.50 changes the sign."),
    "cash.filter.field.volume_pct": ("percent", "Measure current volume relative to mean reference volume.",
        "Current 180 shares versus a 120-share mean.", "150%", "50%", "50% is the increase alone."),
    "cash.filter.field.efficiency_pct": ("percent", "Divide absolute net movement by total absolute close-to-close travel.",
        "Net move ₹3 after ₹5 of travel.", "60%", "40%", "Zero travel makes this ratio unavailable."),
    "cash.filter.op": ("comparison", "Choose whether equality counts when comparing a feature with its threshold.",
        "Require at least 100 bp, including equality.", "gte", "gt", "A strictly greater test excludes exactly 100."),
    "cash.filter.threshold": ("field units", "Compare the unrounded feature ratio with an integer threshold in its own units.",
        "A return of 99.9 bp is tested against at least 100 bp.", "Fails", "Rounds up and passes", "Exactly 100 bp passes the inclusive comparison."),
    "cash.expression": ("condition group", "Combine structure conditions using AND or OR with all required evidence present.",
        "Two available checks yield true and false under OR.", "Group passes", "Group fails", "Changing OR to AND fails the group."),
    "cash.invalidation": ("veto", "A true invalidation group vetoes an otherwise qualified signal.",
        "All required gates pass but an exclusion condition is true.", "Veto", "Enter", "With that exclusion false, this particular veto clears."),
    "cash.structure": ("conditions", "Require all listed structure conditions on completed groups.",
        "One required test passes and the comparison series for another is missing.", "Evidence missing", "Assume the peer held", "A valid aligned comparison allows both checks to be evaluated."),
    "cash.structure.comparison": ("peer symbol", "SMT and PSP require a distinct aligned comparison symbol.",
        "An SMT check names its own primary symbol as peer.", "No valid comparison", "Perfect match", "A distinct peer with matched intervals allows comparison."),
    "cash.structure.lookback": ("groups", "Collect the configured number of prior groups plus one tested group.",
        "Lookback 3 on five-minute bars.", "20 minutes", "15 minutes", "Fifteen minutes supply only the three references."),
    "cash.structure.minutes": ("minutes", "Align complete groups to the session opening time.",
        "A five-minute group begins at 09:15 IST.", "Ends at 09:20", "Ends at 09:19", "Missing the 09:17 minute breaks this group."),
    "cash.structure.pattern": ("pattern", "Choose which relationship between completed groups to test.",
        "A rule compares only the current low with the high two groups back for a bullish gap.", "FVG", "SMT", "SMT also needs a matched peer."),
})


def _add(prefix, unit, cases):
    for name, case in cases.items():
        _CASES[prefix + "." + name] = (unit, *case)


_add("cash.structure.pattern", "completed groups", {
    "bos": ("A bullish break of structure requires a close above the preceding lookback high.",
            "Prior highs 100, 103, 101 and new close 104.", "Bullish break", "No break", "Closing at 103 only matches the high."),
    "break": ("Compare the close with the whole preceding range. This cash test shares the BOS predicate.",
              "Bearish test with prior lows 98, 99 and close 97.", "Break below", "Still inside", "An intrabar low of 97 with close 98 fails."),
    "choch": ("A bullish change of character needs descending highs and lows followed by a close above all prior highs.",
              "Highs 105, 104, 103 and lows 100, 99, 98. New close 106.", "Bullish shift", "Trend intact", "Equal prior lows break the strict declining sequence."),
    "cisd": ("For a bullish change in delivery, close above the open of the previous bearish body.",
             "Previous open 103 and close 100, new close 104.", "Confirmed", "Unconfirmed", "Closing at 103 fails the strict test."),
    "equal": ("A bullish check needs at least two equal lookback lows, a dip below and a close inside.",
              "Prior range 100 to 105 with two lows at 100. Dip to 99 and close at 101.", "Pass", "Fail", "Changing one low to 100.05 leaves only one exact low."),
    "prior": ("Use the immediately preceding group’s extreme.",
              "Highs 105 then 102. Current close 103.", "Above prior high", "Must exceed 105", "A close of 102 only touches the preceding high."),
    "session": ("Freeze the first complete groups in each uninterrupted session segment. Restart the lookback after a break.",
                "The morning high was 108. After a break the first three groups peak at 104. Group four closes at 105.",
                "Clears the new high of 104", "Must clear the morning high of 108",
                "If the first group after reopening is missing, the segment has no verified opening range."),
    "psp": ("For a bullish paired check require a rising primary body and falling peer body on aligned groups.",
            "Primary moves from 100 to 101 while its peer moves from 202 to 200.", "Opposite bodies", "Same direction", "A flat peer body fails."),
    "sweep": ("For a bullish sweep dip below the lookback low and close inside without breaching the high.",
              "Range 100 to 105, current low 99, high 104 and close 101.", "Reclaimed", "Outside", "A high of 106 crosses both sides and fails."),
    "block": ("For a bullish block, a bearish base must be followed by a close above its high, then a first defended return.",
              "Base high 101, next close 103, first revisit low 101 and close 102.", "Held the edge", "Lost the edge", "An earlier revisit consumes this first return."),
    "crt": ("Check both edges of the prior group.", "Prior 100 to 103, low 99, high 102 and close 101.",
            "Reclaimed", "Outside", "Breaching both edges would fail."),
    "fvg": ("Compare the outer groups.", "First high 100 and third low 101.", "Gap of 1", "Touch only", "Equality removes the gap."),
    "smt": ("Check the aligned peer low.", "Primary reclaims its low. Peer low 200 equals its prior low.",
            "Peer holds", "Peer breaks", "A peer at 199 would breach its low."),
})
for op, meaning, test, answer, other, edge in (
    ("gt", "Strictly greater excludes equality.", "100 > 100", "False", "True", "101 passes."),
    ("gte", "Greater or equal includes the boundary.", "100 ≥ 100", "True", "False", "99 fails."),
    ("lt", "Strictly less excludes equality.", "100 < 100", "False", "True", "99 passes."),
    ("lte", "Less or equal includes the boundary.", "100 ≤ 100", "True", "False", "101 fails."),
):
    _CASES["cash.filter.op." + op] = ("basis points", meaning, test, answer, other, edge)
for minutes in (1, 3, 5, 10, 15, 30, 60):
    _CASES[f"cash.structure.minutes.{minutes}"] = (
        "minutes", f"Combine {minutes} contiguous M1 candles per session-aligned group.",
        "With lookback three, count the source minutes for three references and one signal group.",
        f"{4 * minutes} minutes", f"{3 * minutes} minutes",
        f"With only {4 * minutes - 1} minutes the fourth group is incomplete.")

_add("cash.side", "VWAP direction", {
    "both": ("Permit either sign of displacement from VWAP.", "A close equals VWAP.", "Neither side", "Choose both", "A higher close allows only the buy direction."),
    "buy": ("Allow only closes strictly above the weighted price.", "Close ₹101, VWAP ₹100.", "Buy gate passes", "Buy gate fails", "₹99 is on the sell side."),
    "sell": ("Allow only closes strictly below the weighted price.", "Close ₹99, VWAP ₹100.", "Sell gate passes", "Sell gate fails", "₹101 is on the buy side."),
})
_add("order.side", "FX points", {
    "buy": ("A market buy starts at the ask before costs.", "Bid 110000, ask 110012, no slippage.", "110012", "110000", "A sale would use 110000."),
    "sell": ("A market sell starts at the bid before costs.", "Bid 110000, ask 110012, no slippage.", "110000", "110012", "A purchase would use 110012."),
})
for symbol, other in (("EURUSD", "GBPUSD"), ("GBPUSD", "EURUSD")):
    _CASES["order.symbol." + symbol.lower()] = (
        "base currency", f"An order for {symbol} specifies units of {symbol[:3]}.",
        f"A {symbol} position has 2,000 base units.", f"2,000 {symbol[:3]}", f"2,000 {other[:3]}",
        f"A quote for {other} cannot fill this order.")

_add("watch", "recording rule", {
    "kind": ("Select a closed-bar predicate and supply only its required inputs.", "The rule requires a user-specified price level.", "Level crossing", "Range breakout", "A breakout needs a lookback instead."),
    "level": ("Use a positive level only for LEVEL_CROSS.", "A level of 1.1000 accompanies a crossing rule.", "Allowed", "Unexpected", "A zero level is invalid."),
    "name": ("Give the watch a nonempty trimmed label.", "A name contains only spaces.", "Rejected", "Saved", "A visible label of 48 characters fits."),
    "symbol": ("Use a specific recorded symbol or the wildcard for all recorded symbols.", "A watch uses * in a two-symbol recording.", "Test both separately", "Merge the quotes", "Setting EURUSD limits checks to that exact symbol."),
    "side": ("Build the watch entirely from the chosen side of each recorded bar.", "The side field is omitted.", "Bid", "Ask", "Choosing ask can move a test across a nearby level."),
    "frame": ("Use completed UTC slots and keep the entire rule window shorter than eight hours.", "Eleven H1 bars are needed for an SMA crossing.", "Too long", "Fits", "Eleven M30 bars need only 330 minutes."),
    "direction": ("Apply direction after finding the crossing.", "An upward event meets a DOWN-only rule.", "Filtered", "Recorded", "BOTH lets the upward event through."),
    "lookback": ("A breakout needs the specified prior bars plus the tested bar.", "Lookback four on M5.", "25 minutes", "20 minutes", "Only four bars leave the signal candle missing."),
})
for frame, minutes in (("m1", 1), ("m2", 2), ("m3", 3), ("m5", 5), ("m10", 10), ("m15", 15), ("m30", 30), ("h1", 60)):
    _CASES["watch.frame." + frame] = (
        "minutes", f"{frame.upper()} uses complete {minutes}-minute UTC slots.",
        "Find the span of a three-bar FVG before recording overlap confirmation.",
        f"{minutes * 3} minutes", f"{minutes * 2} minutes",
        "One missing slot makes the suffix ineligible, even if the other two bars look like a gap.")
_add("watch.direction", "direction", {
    "both": ("Allow upward and downward events independently.", "Close falls from 101 to 99 through 100.", "Down event", "Filtered", "A close at 100 does not cross."),
    "up": ("Retain upward events only.", "Close rises from 100 to 101 through level 100.", "Up event", "Filtered", "A downward crossing is filtered."),
    "down": ("Retain downward events only.", "Close falls from 100 to 99 through level 100.", "Down event", "Filtered", "An upward crossing is filtered."),
})
_add("watch.side", "recorded price", {
    "bid": ("A bid watch compares only bid closes.", "Bid moves 99 to 100 while ask moves 100 to 101 at level 100.", "No bid crossing", "Up crossing", "A bid close of 101 would cross."),
    "ask": ("An ask watch compares only ask closes.", "Bid moves 99 to 100 while ask moves 100 to 101 at level 100.", "Up crossing", "No ask crossing", "An ask close of 100 would only touch."),
})
_add("watch.kind", "completed bars", {
    "breakout": ("Close strictly outside the preceding lookback range.", "Lookback two, prior highs 101 and 103, new close 104.", "Up breakout", "No breakout", "Close 103 only matches the high."),
    "sma_cross": ("Compare SMA5 with SMA10 across two consecutive closes using eleven bars.",
                  "Ten closes at 100 followed by 110.", "Up, short 102 vs long 101", "No cross", "An eleventh close of 100 keeps both averages equal."),
    "level_cross": ("Start on or below a level and finish strictly above it for an upward event.",
                    "Level 100 with closes 100 then 101.", "Up crossing", "No crossing", "Two closes above the level do not form a new crossing."),
    "fvg": ("Test for strict separation between the first and third wicks.",
            "First high 100, third low 102.", "Up gap of 2", "No gap", "A low of 100 merely touches."),
    "reclaim": ("Sweep one side of the previous range and close inside.",
                "Prior 100 to 105, new low 99, high 104, close 101.", "Up reclaim", "No reclaim", "A close at 100 is on the boundary."),
    "engulf": ("A bullish body must open below the prior bearish close and close above its open.",
               "Prior open 103 to close 101, new open 100 to close 104.", "Up engulf", "No engulf", "Opening at 101 fails the strict inequality."),
    "inside_break": ("The middle range must be strictly inside the first before the third close breaks out.",
                     "Ranges 100–105 then 101–104, third close 106.", "Up break", "No break", "A middle high of 105 spoils the inside test."),
    "break_retest": ("After a close above the first high, revisit it without reaching the opposite edge and finish above.",
                     "Range 100–105, middle close 106, final low 105 and close 107.", "Up retest", "No retest", "A final low of 106 leaves the high untouched."),
    "sweep_shift": ("First sweep the low and close inside, then close beyond the opposite high.",
                    "Range 100–105, middle 99–104 closes at 101, last close 106.", "Up shift", "No shift", "A last close of 105 would fail."),
})

_add("crt.confirm", "completed bars", {
    "cisd": ("To confirm a bullish shift in delivery, close a rising body above the first open of the preceding bearish run.",
             "After a bullish candle the next two bearish bodies start at 105 and 103. A bullish candle closes at 106.", "Confirmed above 105", "Use 103", "A close at 105 is insufficient."),
    "mss": ("For a bullish shift, break the newer lower swing high on a fresh bullish close with body at least half the range.",
            "Confirmed radius-two highs 108 then 105. First break opens 103 and closes 106 within 102–107.", "Confirmed", "Body too small", "A body of two in this five-point range is too small."),
})
_add("crt.entry", "FX points", {
    "level": ("Rest a limit at the broken confirmation level on a later executable quote.",
              "A long confirms 110000. The next ask is 109999.", "Fill at 110000", "Improve to 109999", "An ask of 110001 leaves the limit waiting."),
    "fvg": ("Require separated outer wicks and a directional middle body at least half its range. Use the near gap edge on creation.",
            "First high 100, third low 103. Middle rises four of six points and the third closes at 105.", "Long edge 103", "Long edge 100", "A two-point middle body in six fails."),
    "ob": ("Link the gap impulse to a qualifying break on candle two or three and find a fresh opposing origin.",
           "The qualifying bearish origin spans 99–103 and a bullish departure leaves it fresh.", "Buy edge 103", "Buy edge 99", "Without the linked break the gap alone does not create a block."),
    "ifvg": ("A return through a gap reverses its direction on a close beyond the far edge.",
             "A bullish gap spans 100–103. A crossing candle trades through it and closes at 99.", "Bearish inversion", "Still bullish", "Closing at 100 alone does not flip it."),
    "breaker": ("A broken order block flips only with a supporting structure event.",
                "A bullish block spans 100–103. A crossing candle closes at 99 with a bearish structural break.", "Bearish breaker", "Fresh buy block", "Without the break event this flip fails."),
})
_add("crt.filter", "study branch", {
    "base": ("Compare independent entry models for the same confirmed setup.",
             "A level fills while the gap entry never qualifies.", "Separate outcomes", "One shared fill", "Reusing the level fill would invent an entry for the gap branch."),
    "smt": ("Require confirmed direction-matched divergence strictly before the intermediate decision.",
            "Decision 10:00, matching proof confirmed at 09:59 after the sweep.", "Prior proof", "Too late", "Proof at 10:00 is not earlier."),
    "mtf": ("Start a fresh third-timeframe confirmation search after the intermediate close.",
            "An M15 decision closes at 10:00. An M3 candidate opens at 09:57.", "Too early", "Eligible", "An M3 candidate opening at 10:00 can qualify after closing."),
    "both": ("Require prior SMT and the additional timeframe confirmation on the same setup.",
             "The lower-frame signal is present but matching peer proof arrives late.", "Blocked", "Qualified", "Timely peer evidence could admit the lower-frame result."),
    "nested": ("Check a defended larger gap, a return to a published middle-frame zone and a later child confirmation.",
               "The middle-frame zone appears at 10:00 and a child touches it at 09:57.", "Too early", "Valid retest", "A child opening at 10:00 can test the published zone."),
})
_add("crt.ny", "New York clock", {
    "intrabar": ("Once the setup is known, an intrabar break uses the first bid strictly through the level.",
                 "Long level 100. Bid reaches 101 at 09:02 but the M5 candle closes at 99.", "Break at 09:02", "Wait until 09:05", "An exact bid of 100 is only a touch."),
    "close": ("After an unbroken H1 decision, require a completed M5 close through the level before the window ends.",
              "Long level 100. Bid reaches 101 at 09:02 and the 09:05 close is 99.", "No close break yet", "Break at 09:02", "A 09:05 close of 101 would confirm."),
})
_add("crt.outcome", "FX points", {
    "stop": ("A filled long stops on the first executable bid at or below the stop.",
             "Entry 100, stop 90, target 120 and next bid 89.", "−11 points", "−10 guaranteed", "A bid of 91 leaves the stop untouched."),
    "target": ("Cap a favorable target exit at the target price.",
               "Long entry 100, stop 90 and target 120. Bid jumps to 122.", "+20 points or 2R", "+22 points", "A bid at 119 is short of target."),
    "time": ("An open trade still between its levels closes on an executable quote at or after the deadline.",
             "Long entry 100, stop 90, target 120. Deadline bid 104.", "+4 points", "Zero automatically", "With no exit quote the fill stays unresolved."),
    "cancelled": ("A pending long is cancelled if a protective boundary is reached before an entry fill.",
                  "Limit 100, target 120. Bid hits 120 first while ask stays above 100.", "No position", "Target profit", "An earlier ask of 100 could have filled."),
    "expired": ("An unfilled entry lapses after its complete eligibility window.",
                "Buy limit 100, all eligible asks above 100, no boundary breach or gap.", "Expired", "Stopped", "An earlier quote outage changes the result to a data gap."),
    "invalid_geometry": ("A long entry must be strictly between its lower stop and higher target.",
                         "Stop 100, entry 100, target 120.", "Zero risk is invalid", "Unlimited R", "A stop of 90 restores positive risk."),
    "unresolved_fill": ("Keep the entry without estimating an exit when executable prices end too soon.",
                        "Long filled at 100 and last bid 102 precedes the deadline with no hit.", "Unresolved", "Book +2", "A bid of 102 at the deadline could close it."),
    "level_passed": ("A boundary visited before the decision removes the opportunity.",
                     "Target 120 is reached before confirmation.", "Skip entry", "Count a target", "A high of 119 alone leaves that boundary intact."),
    "block_used": ("Do not leave a buy block waiting for a second visit after bid touches and leaves without an ask fill.",
                   "Buy edge 100, quotes 100/101 then 101/102.", "First visit consumed", "Filled at 100", "An ask of 100 on the first visit would fill."),
    "data_gap": ("Separate an interrupted quote history from a fully observed wait.",
                 "No fill yet and an outage interrupts the remaining window.", "Data gap", "Expired with full evidence", "A complete window can establish an expiry."),
    "no_confirmation": ("A setup needs the selected confirmation before the cutoff.",
                        "CISD needs a bullish close above 105. All closes remain at or below it through a complete window.", "No confirmation", "Confirmed", "A timely qualifying close at 106 changes the result."),
    "no_zone": ("Search for a newly formed or flipped eligible zone after confirmation.",
                "Only an old gap exists with no new formation before the deadline.", "No eligible zone", "Reuse the old gap", "A new qualifying gap can arm on its own creation bar."),
    "peer_gap": ("Require uninterrupted paired bars across the raid through confirmation.",
                 "One required comparison interval is missing.", "Peer gap", "No divergence proved", "Complete alignment permits the divergence test."),
    "clock_mismatch": ("The paired reference candle must reproduce the primary OHLC at the same timestamp.",
                       "The primary closes at 105 and its reference copy at 104.", "Mismatch", "Aligned by time alone", "Matching all four prices removes this discrepancy."),
    "no_prior_smt": ("The matched confirmation must strictly precede the decision.",
                     "Both timestamps are 10:00 on complete histories.", "No prior SMT", "Accepted", "A valid 09:59 confirmation would precede the decision."),
    "no_parent_gap": ("Find a direction-matched gap known before the first setup candle and defended during the setup.",
                      "The only gap forms on the raid itself.", "No prior parent gap", "Valid parent gap", "A previously untouched older gap can qualify when defended."),
    "no_parent_touch": ("Require a defended return to a published middle-frame zone.",
                        "Zone 100–103 and all later child lows above 103.", "No return", "Touch", "A low of 103 and close 104 intersects and defends it."),
})
for prefix in ("crt.study", "crt.ny.study"):
    _add(prefix, "study configuration", {
        "broker": ("Select one verified quote archive for the study.",
                   "An MT5 request has only Exness history available.", "Missing selected archive", "Substitute Exness", "A matching MT5 manifest permits the coverage check."),
        "broker.mt5": ("Resolve the MT5 archive and its matching supplements.",
                       "A day exists only under Exness.", "Missing MT5 day", "Merge feeds", "The day must be covered on the chosen feed."),
        "broker.exness": ("Use the separate Exness archive for Exness studies.",
                          "An MT5 day overlaps a verified Exness day.", "Use Exness", "Choose the larger file", "With no Exness archive the study cannot use MT5 as a substitute."),
        "start": ("Start on or before the end date and allow for earlier reference data.",
                  "Study starts on 3 June and ends on 2 June of the same year.", "Invalid range", "Reverse automatically", "Using 2 June for both dates passes date ordering."),
        "end": ("The end date must precede the fifth calendar anniversary.",
                "Start 1 June 2021 and end 1 June 2026.", "Outside allowed span", "Exactly allowed", "31 May 2026 is inside the date limit."),
        "extra_cost_points": ("Subtract a fixed round-trip allowance once from each closed result.",
                              "Gross 20 points, risk 10 and extra cost 2.", "18 points or 1.8R", "16 points or 1.6R", "An unresolved fill supplies no closed points to adjust."),
        "symbol": ("Select the primary series before pairing a comparison.",
                   "Primary GBPUSD needs a matched comparison.", "EURUSD", "AUDUSD", "AUDUSD pairs with NZDUSD instead."),
    })
    for symbol, peer in (("EURUSD", "GBPUSD"), ("GBPUSD", "EURUSD"), ("AUDUSD", "NZDUSD"), ("NZDUSD", "AUDUSD")):
        _CASES[prefix + ".symbol." + symbol.lower()] = (
            "paired symbols", "Use the fixed same-feed comparison for this primary.",
            f"Find the paired symbol for {symbol}.", peer, symbol,
            f"A {peer} bar from another interval cannot establish contemporaneous evidence.")
_add("crt.study", "timeframe", {
    "frames": ("Choose the parent clock and its confirmation interval together.",
               "An H4 parent uses which confirmation frame?", "M15", "H1", "The D1 study uses H1."),
    "frames.d1/h1": ("One daily window contains hourly confirmation bars.",
                     "Count the H1 slots in a complete 24-hour D1 window.", "24 slots", "12 slots", "Its optional third timeframe is M5, not M3."),
    "frames.h4/m15": ("Use quarter-hour confirmation bars in the four-hour parent.",
                       "Count all M15 slots in four full hours.", "16 slots", "4 slots", "One hour alone supplies only four M15 slots."),
    "child_frame": ("Use M1 or M3 beneath H4/M15 and M5 beneath D1/H1 when Phase 3 is on.",
                    "Phase 3 H4/M15 leaves the child frame unset.", "Defaults to M3", "Defaults to M5", "Explicit M5 is invalid for H4/M15."),
    "phase2": ("Add independent zone entry comparisons to the confirmed setup.",
               "Count FVG, order block, inverse gap and breaker alternatives.", "Four zone types", "Two zone types", "Disabling Phase 2 excludes these zone comparisons."),
    "phase3": ("Add peer and third-frame tests after the matched entry comparison.",
               "Phase 3 requested while Phase 2 is off.", "Reject configuration", "Skip Phase 2", "Enabling Phase 2 satisfies this dependency."),
    "expanded": ("Combined range comparisons depend on both earlier comparison phases.",
                 "Expanded study with Phase 2 enabled and Phase 3 disabled.", "Reject configuration", "Run expanded", "Both phases enabled satisfy the dependency."),
})
_add("crt.ny.study", "New York time", {
    "first_hour": ("Choose the first local H1 raid start, then wait for that hour to close.",
                   "A 06:00 raid is selected.", "Known at 07:00", "Known at 06:00", "An unfinished 06:59 candle cannot provide its final close."),
    "first_hour.6": ("Start with the 06:00 raid using hourly SMT.",
                     "The 06:00–07:00 raid has just closed.", "Hourly reference allowed", "Session reference allowed", "Session mode requires a later raid start."),
    "first_hour.7": ("Start no earlier than the 07:00 New York raid.",
                     "Find the first complete raid close.", "08:00", "07:00", "An earlier raid closing at 07:00 is excluded."),
    "smt_reference": ("Choose paired hourly extremes or a pre-session range for divergence.",
                      "The study uses paired prior H1 extremes.", "Hourly", "Session", "Session mode compares with the pre-window aggregate."),
    "smt_reference.hourly": ("Compare prior extremes over two to six hours with anchors at most one hour apart.",
                             "Aligned lows move from 100 to 99 and 200 to 201.", "Opposite moves", "Both swept", "A peer low of 200 yields zero change and fails the strict divergence test."),
    "smt_reference.session": ("Compare the completed pre-window range with the subsequent NY AM observations.",
                              "A session comparison starts its first raid at 06:00.", "Too early", "Allowed", "A 07:00 start permits an hour of session evidence by 08:00."),
    "require_daily": ("Require the prior daily reference and a corresponding breach when enabled.",
                      "Daily confirmation is required but the previous day is missing.", "Skip the setup", "Assume a breach", "Turning it off still leaves the H4 gate."),
    "use_fvg": ("Prefer an eligible fresh gap retest when enabled and fall back to the trigger level otherwise.",
                "Trigger 105 and a valid bullish retest edge 103 above stop 100.", "Use 103", "Always 105", "Disabling this option retains 105."),
})

_add("builder.indicators", "default configuration", {
    "crt": ("Aggregate twelve complete M5 bars for an H1 reference.", "Only eleven M5 bars have closed in the hour.", "Incomplete reference", "Publish H1", "The twelfth contiguous close completes the group."),
    "fvg": ("Under default wick geometry require separation of the outer candles.", "First high 101, third low 103.", "Two-point gap", "Three-point gap", "A third low at 101 merely touches."),
    "liquidity": ("Start with two sufficiently separated matching touches and the five-basis-point equality tolerance.", "A confirmed level has just one touch.", "Too few touches", "Active pool", "A second equal touch with the required separation meets this count."),
    "order_block": ("The default block uses the source candle’s full wick range.", "A confirmed source spans 98–105 with body 100–102.", "98 to 105", "100 to 102", "Body geometry would omit the wick extremes."),
    "smt": ("Match positive-pair swings and wait for the configured confirmation delay.", "Default period three and two-bar alignment. The pivots are three bars apart.", "Outside alignment", "Matched", "Two bars apart is inside the alignment tolerance, subject to confirmation."),
    "structure": ("Default strict pivots need three bars on each side.", "A candidate high has three left neighbors and two closed right neighbors.", "Wait one bar", "Confirmed high", "A tied high in the completed window fails the strict test."),
})
_add("builder.observations", "typed evidence", {
    "bos_direction": ("Use the direction of a confirmed break of structure.", "Confirmed bullish BOS tested for BULLISH.", "Matches", "Needs a bearish event", "A bullish CHOCH belongs to another field."),
    "choch_direction": ("Test direction only on confirmed changes of character.", "A confirmed bearish CHOCH is tested for BULLISH.", "No match", "Matches", "The same event matches BEARISH."),
    "crt_midpoint": ("Use the current active reference midpoint.", "Low 100 and high 106.", "103", "106", "An expired reference cannot supply the current midpoint."),
    "crt_reclaim": ("Use the boundary actually swept and reclaimed.", "Price breached the low and confirmed back inside.", "LOW_SWEPT_RECLAIMED", "HIGH_SWEPT_RECLAIMED", "An unconfirmed candidate cannot supply this event."),
    "crt_reference": ("Check for an active reference on the selected clock.", "A complete reference is active before any breach.", "ACTIVE", "Reclaim required", "A partial hour cannot create this reference."),
    "crt_state": ("Separate an expansion observation from arrival at the far boundary.", "An expansion event exists, but the far edge is unvisited.", "EXPANSION_OBSERVED", "OPPOSITE_BOUNDARY_REACHED", "The opposite boundary needs its own event."),
    "fvg_active": ("Accept a live gap or a partially mitigated gap for this current-state field.", "The latest revision says FULLY_MITIGATED.", "Outside active states", "Still active", "A partially mitigated gap remains eligible."),
    "fvg_state": ("Read a historical transition in the gap’s life.", "A wick filled half of a two-point gap.", "PARTIALLY_MITIGATED", "FULLY_MITIGATED", "A wick through the far edge fully mitigates it."),
    "liquidity_active_pool": ("Use only a pool still marked ACTIVE at the cutoff.", "The latest status is SWEPT.", "No longer active", "Active", "Before that revision an active pool can qualify."),
    "liquidity_pool": ("Test the lifecycle event recorded for the pool.", "A sweep followed by a reclaim produces a SWEPT event.", "SWEPT", "BROKEN", "A close through the boundary can produce a break instead."),
    "liquidity_sweep": ("Require a confirmed sweep or break.", "A pool breach is still marked as a candidate.", "Wait for confirmation", "Count a sweep", "A confirmed BROKEN event can be tested."),
    "order_block_active": ("Check the latest block status for remaining eligibility.", "A block is TOUCHED without full mitigation.", "Allowed state", "Already exhausted", "A fully mitigated block is outside the active list."),
    "order_block_state": ("Read the block’s historical lifecycle, including completion.", "The latest event says FULLY_MITIGATED.", "Valid history", "Invalid observation", "The same event fails an active-only query."),
    "smt_confirmed": ("Match the recorded direction of a confirmed positive-pair divergence.", "A confirmed bullish event is tested for bearish.", "No match", "Matches", "Selecting bullish matches the direction. A candidate supplies no confirmation."),
    "smt_leader": ("Identify the leg that extended the extreme in a confirmed divergence.", "The primary makes a lower low while the comparison holds.", "primary", "comparison", "Reverse the legs and the leader changes."),
    "smt_laggard": ("Identify the leg holding its prior extreme in a confirmed divergence.", "The primary makes a lower low while the comparison holds.", "comparison", "primary", "If both extend lower, the example no longer demonstrates divergence."),
    "structure_break": ("Read the confirmed break type independently from direction.", "A continuation event is classified as BOS.", "BOS", "CHOCH", "A change of character has a separate code."),
    "structure_break_price": ("Use the confirmed break price for numeric comparisons.", "The break closes at 106 above a swing at 105. Test strictly above 105.", "Passes at 106", "Fails at 105", "A close exactly at the threshold would fail a strict comparison."),
    "structure_pivot": ("Select the side of a confirmed pivot.", "A wick high is strictly above all required neighbors.", "HIGH", "LOW", "Missing right-hand neighbors make that pivot premature."),
})
# Ask which implementation is available. Keep the catalog verdict for feedback.
for key, (request, allowed, unavailable) in {
    "arbitrary_expression": ("Test a confirmed swing high.", "Select a typed high-pivot comparison",
                             "Evaluate a free-form expression"),
    "atr_fvg": ("Set a minimum gap width.", "Use a fixed price distance", "Use a multiple of ATR"),
    "crt_native_or_other_htf": ("Choose a CRT reference.", "Build H1 from twelve complete M5 bars",
                                "Read a native H4 candle"),
    "data_readiness": ("Handle missing source data.", "Require readiness before evaluating the rules",
                       "Let an optional rule bypass readiness"),
    "evidence_eligibility": ("Select evidence for a rule.", "Require an eligible registry event",
                             "Accept an unregistered chart event"),
    "inverse_smt": ("Set up the EURUSD and GBPUSD comparison.", "Use the positive pair relationship",
                    "Use the inverse pair relationship"),
    "previous_period_level": ("Choose a numeric price observation.", "Read a confirmed structure break price",
                              "Read the prior-week high from a chart overlay"),
    "session_membership": ("Restrict the strategy to its calendar.", "Check the calendar as a scope requirement",
                           "Use session shading as an entry predicate"),
    "smt_candidate_or_absence": ("Test for divergence.", "Use confirmed evidence from both legs",
                                 "Treat a missing leg as confirmed absence"),
    "structure_trend": ("Verify the direction of a historical break.", "Read the confirmed BOS direction",
                        "Read the latest trend label"),
}.items():
    _CASES["builder.unsupported." + key] = (
        "schema capability", f"{request} {allowed}.",
        request, allowed, unavailable, f"Unavailable approach · {unavailable}.")


# Context, clock, boundary and where to verify the result. The display player
# never executes a setting, including when it describes a command.
_CONTEXTS = {
    "builder": ("Strategy Builder", "Closed evidence",
                "A supported field still needs eligible evidence at the decision time.",
                "Compare the saved schema version, producer and evidence timestamp."),
    "crt": ("CRT study", "Historical study",
            "A setup alone gives no fill. Use executable quotes after the decision.",
            "Inspect the study branch, confirmation time and subsequent bid and ask."),
    "cash": ("Indian cash", "Session M1",
             "A matching test still needs all gates, sufficient capital and a usable price.",
             "Compare the venue, completed groups and paper decision trace."),
    "daily": ("Daily simulation", "D1",
              "The close informs the next open. Fees and availability can change realized returns.",
              "Compare the close signal, next opening price and simulated ledger."),
    "watch": ("Recording watch", "Closed UTC slots",
              "Missing slots are skipped. A watch event never submits an order.",
              "Check the recording side, slot times and confirmation boundary."),
    "order": ("Paper order", "Quote replay",
              "One price point is 0.00001 USD per base unit. A request alone gives no fill.",
              "Compare the submitted terms with the next eligible quote and simulated fill."),
    "risk": ("Paper portfolio risk", "Before sizing",
             "One basis point is 0.01%. The smallest available budget and size grid can bind first.",
             "Compare the equity, open risk and remaining capacity in the paper preview."),
    "command": ("Paper command", "Replay state",
                "A valid command still depends on the current revision and session state.",
                "Read the replay event and subsequent book state without repeating a command."),
    "management": ("Position management", "Strategy definition",
                   "These are strategy terms. Execution depends on support in the chosen simulator.",
                   "Compare the saved management fields with the simulator’s supported settings."),
    "policy": ("Risk policy", "Strategy definition",
               "These limits define a policy. Other portfolio and execution limits can be stricter.",
               "Compare the versioned policy and the risk checks in the paper simulation."),
}


def _contract(settings):
    if not settings:
        return ""
    field = settings.get("field", settings)
    spec = next((entry for entry in field.get("anyOf", ()) if entry.get("type") != "null"), field)
    parts = []
    if "selected" in settings:
        parts.append("selected " + str(settings["selected"]))
    if choices := spec.get("enum"):
        parts.append("choices " + ", ".join(map(str, choices)))
    for key, word in (("minimum", "minimum"), ("maximum", "maximum"), ("exclusiveMinimum", "above"),
                      ("exclusiveMaximum", "below"), ("minLength", "minimum length"), ("maxLength", "maximum length"),
                      ("multipleOf", "multiple of"), ("maxItems", "item limit"), ("maxProperties", "mapping limit")):
        if key in spec:
            parts.append(f"{word} {spec[key]}")
    if "default" in field:
        default = field["default"]
        parts.append("default " + ("unset" if default is None else str(default).lower()))
    return " · ".join(parts)


def _builder(record, section):
    spec = record["settings"]
    if section == "unsupported":
        # Both registries carry the original v1 message for CRT. Refer to the
        # pinned aggregation requirement without mislabelling v2 as v1.
        if record["id"].endswith(".crt_native_or_other_htf"):
            spec = "CRT requires a complete H1 reference aggregated from M5 candles."
        return spec, "Schema validation"
    if section == "observations":
        label = " · ".join((spec["indicator"], ", ".join(spec["state_requirements"]),
                            ", ".join(spec["operators"]), ", ".join(spec["values"]))).rstrip(" ·")
        if required := spec.get("requires_bound_observation"):
            label += " · requires the same " + required + " event"
        return label, " or ".join(spec["state_requirements"]).lower() + " evidence"
    terms = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in spec["defaults"].items() if v is not None)
    return terms + " · roles " + ", ".join(spec["roles"]), " or ".join(spec["timeframes"])


_NAMES = {
    "crt.entry.ob": "Order block", "crt.entry.fvg": "Fair value gap",
    "crt.entry.ifvg": "Inverted fair value gap", "crt.entry.level": "Level retest",
    "crt.entry.breaker": "Breaker block", "crt.confirm.mss": "Market structure shift",
    "crt.confirm.cisd": "Change in state of delivery", "crt.ny.intrabar": "Intrabar break",
    "crt.ny.close": "M5 close break", "watch.kind.sma_cross": "SMA crossover",
    "watch.kind.fvg": "Fair value gap", "cash.structure.pattern.psp": "Opposite peer bodies",
    "command.order": "Order payload", "command.protection": "Protective levels",
    "cash.filter.field.distance_vwap_bps": "Distance from VWAP",
}


def lesson(record):
    """Build a fresh lesson for an explicit, reviewed inventory record."""
    key = record["id"]
    family, _, suffix = key.partition(".")
    tag = key
    if family == "builder":
        version, _, item = suffix.partition(".")
        if version not in ("v1", "v2") or (version == "v1" and item in ("observations.smt_leader", "observations.smt_laggard")):
            return None
        tag = "builder." + item
    if tag not in _CASES:
        return None
    heading, frame, limits, live = _CONTEXTS[family]
    unit, meaning, test, correct, other, edge = _CASES[tag]
    context = ""
    capability = tag.startswith("builder.unsupported.")
    if family == "builder":
        section = item.partition(".")[0]
        heading += " " + version
        context, frame = _builder(record, section)
        if capability:
            heading += " · Capability check"
            limits = "A supported alternative can change the original strategy. Recheck its intent and evidence."
    else:
        context = _contract(record.get("settings"))
        if key.startswith("crt.ny."):
            heading = "New York reversal"
        elif key.startswith("cash.structure."):
            heading = "Cash structure"
    label = _NAMES.get(key, record["label"].replace("_", " ")).replace("Smt", "SMT").replace("Fvg", "FVG")
    title = heading + " · " + label
    aliases = list(dict.fromkeys([record["label"], suffix.replace(".", " "), key]))
    if key in LESSONS:
        guide = deepcopy(LESSONS[key])
    else:
        guide = _lesson(title, aliases, record["market"], frame, record["source"],
                        prerequisites=("data.ohlc",), difficulty="Intermediate",
                        horizon="Daily" if family == "daily" else "Intraday",
                        summary=meaning, rule=context or f"{unit.capitalize()} · {edge}",
                        example=f"{test} Result · {correct}.",
                        near_miss=edge, limits=limits, live=live)
    inputs = [dict(label="Exercise", value=test)]
    if context and not capability:
        inputs.append(dict(label="Declared settings", value=context))
    question = "Which approach is available?" if capability else "Which result follows?"
    explanation = context if capability else meaning
    guide["demo"] = dict(unit=unit, inputs=inputs, steps=[test, explanation, f"Compare with a changed condition. {edge}"],
                         pass_text=guide["example"], fail_text=guide["near_miss"],
                         check=f"{title} · {test} {question}", correct=correct, incorrect=other,
                         explain=f"{explanation} {edge}")
    return guide
