"""Public, synthetic illustrations for inventory results, safety checks and notices.

Each tuple gives the meaning, source rule, an example of that result, and a
near miss. Clearing one gate alone cannot establish an order or a complete run.
"""

_CASES = {
    # research_backend/app/db.py
    "alert.event.paper.close": (
        "A paper close entered the notice history.",
        "Trace the CLOSE sequence back to its session.",
        "A final exit records a close notice.",
        "An exit request is still waiting.",
    ),
    "alert.event.paper.halt": (
        "A paper halt generated an account notice.",
        "Read the halt reason and event sequence.",
        "The account records a HALT event.",
        "An ordinary rejected entry has its own notice.",
    ),
    "alert.event.paper.reject": (
        "The paper engine rejected a request.",
        "Match the symbol and reason to the REJECT record.",
        "A duplicate order rejection appears in notices.",
        "An accepted pending order has no rejection.",
    ),
    "alert.notice.paper": (
        "A paper event produced a local notice.",
        "Look for a halt, close or rejection in the paper session.",
        "A recorded rejection triggers a notice.",
        "An entry alone falls outside this trigger.",
    ),
    "alert.notice.recording": (
        "A recording alert was logged.",
        "Use the recording alert ID, symbol and direction.",
        "An observed rise creates a stored recording alert.",
        "An armed rule has yet to fire.",
    ),

    # research_backend/app/forward_engine.py
    "outcome.forward_engine.drift": (
        "Expectancy moved below its benchmark.",
        "Look for transition into the below-baseline state.",
        "Accepted comparison falls below backtest for the first time.",
        "A second below-baseline reading adds no new transition.",
    ),
    "outcome.forward_engine.feed_error": (
        "The feed window failed.",
        "Accept only read or recovered windows.",
        "A failed window stops processing.",
        "A recovered window can continue.",
    ),
    "outcome.forward_engine.operator": (
        "The operator requested a halt.",
        "Check the HALT command record.",
        "A recorded halt stops the run.",
        "A pause only suspends entries.",
    ),
    "outcome.forward_engine.paused": (
        "A pause cancelled a pending order.",
        "Check the cancellation reason.",
        "An outstanding order is withdrawn on pause.",
        "A filled position is no longer pending.",
    ),
    "outcome.forward_engine.quote_gap": (
        "The forward book lost quote continuity.",
        "Check freshness across required symbols.",
        "One required quote exceeds the freshness limit.",
        "All required quotes remain fresh.",
    ),
    "outcome.forward_engine.running": (
        "The forward run has started.",
        "Inspect the initialized session state.",
        "A new run enters its monitoring phase.",
        "A completed run is no longer monitoring.",
    ),
    "outcome.forward_engine.stale_feed": (
        "An arriving quote is already stale.",
        "Compare observation time with the quote clock.",
        "Feed lag exceeds the allowed gap.",
        "The quote arrives within tolerance.",
    ),

    # research_backend/app/forward_routes.py
    "alert.notice.forward": (
        "A forward run requires attention.",
        "Review the cited run and verification message.",
        "The worker reports a verification failure for a run.",
        "An ordinary polling cycle needs no verification notice.",
    ),

    # research_backend/app/forward_store.py
    "alert.event.forward.close": (
        "The forward book reports a position close.",
        "Find the run and its CLOSE event.",
        "The last position units exit.",
        "A partial reduction leaves exposure.",
    ),
    "alert.event.forward.complete": (
        "The forward run reached completion.",
        "Confirm the recorded mode and COMPLETE event.",
        "Processing finishes normally with a flat book.",
        "A run stops unexpectedly.",
    ),
    "alert.event.forward.drift": (
        "Forward performance moved below baseline.",
        "Check the comparison linked to the DRIFT event.",
        "Expectancy enters the below-baseline state.",
        "An unchanged positive comparison avoids this notice.",
    ),
    "alert.event.forward.entry": (
        "A forward position opened.",
        "Read the ENTRY record for the instrument and run.",
        "A pending order receives an opening fill.",
        "Submission alone has no entry fill.",
    ),
    "alert.event.forward.halt": (
        "The forward engine raised a halt.",
        "Read the HALT reason before interpreting exposure.",
        "A quote gap halts the run.",
        "A routine observation continues processing.",
    ),
    "alert.event.forward.interrupted": (
        "A forward run ended unexpectedly.",
        "Check how the run terminated and whether it was flat.",
        "An interrupted flat run records an interruption.",
        "Normal completion records a different state.",
    ),
    "alert.event.forward.reject": (
        "The forward engine rejected an order.",
        "Read the REJECT reason in the original run.",
        "A new request violates a risk constraint.",
        "An accepted request joins the pending set.",
    ),
    "alert.event.forward.unpriced": (
        "Exposure remains without a verified exit.",
        "Inspect remaining positions when the run ends.",
        "One position survives an interrupted feed.",
        "The run ends with every position closed.",
    ),

    # research_backend/app/lab_worker.py
    "alert.notice.skipped": (
        "A study session was skipped.",
        "Read the session and recorded error.",
        "A session fails preparation and is skipped.",
        "A completed session supplies results.",
    ),
    "alert.notice.study": (
        "A study worker reported a result.",
        "Check the study key and completion or failure text.",
        "The worker reports a completed study with its trade count.",
        "A queued study has no completion yet.",
    ),

    # research_backend/app/markets/broker.py
    "guard.markets.broker.new_risk_blocked_by_account_state": (
        "The account cannot accept additional exposure safely.",
        "Check account blocks and unsupported exposure before adding risk.",
        "An unrecognized holding prevents a new entry.",
        "A reconciled account has no such block.",
    ),
    "guard.markets.broker.set_gross_per_order_and_daily_loss_limits_and_stay_within_them": (
        "The proposed order has no verified budget across all three limits.",
        "Apply both exposure caps and keep daily loss strictly below its limit.",
        "A projected gross of ₹10,010 exceeds a ₹10,000 cap.",
        "The projection equals ₹10,000 with all other caps clear.",
    ),

    # research_backend/app/markets/daily_workspace.py
    "alert.daily_crossing": (
        "Successive closes crossed the alert level.",
        "Require a previous close strictly on one side and a current close at or beyond the level.",
        "A move from 99 to 100 reaches level 100.",
        "Starting exactly at 100 and rising to 101 is excluded.",
    ),

    # research_backend/app/markets/desk.py
    "alert.price.above": (
        "An observed price reached the upper alert.",
        "Use FX bid or Indian last price on a later observation at or above the level.",
        "An armed level of 100 receives a fresh price of 100.",
        "A price of 99.9 remains below.",
    ),
    "alert.price.below": (
        "An observed price reached the lower alert.",
        "Use FX bid or Indian last price on a later observation at or below the level.",
        "An armed level of 100 receives a fresh price of 99.",
        "A price of 100.1 remains above.",
    ),

    # research_backend/app/markets/forward.py
    "guard.markets.forward.account_changed_refresh_the_chart": (
        "The chart and account may be showing different snapshots.",
        "Match the running account, recording and latest cursor.",
        "The chart submits cursor 40 after the account reached 41.",
        "Both show cursor 41.",
    ),
    "guard.markets.forward.active_recording_required": (
        "The recording no longer proves that observations are current.",
        "Require a running recording with a heartbeat at most 45 seconds old before deadline.",
        "A 46-second-old heartbeat fails.",
        "A recent heartbeat passes this check.",
    ),
    "guard.markets.forward.attach_to_an_active_indian_recording": (
        "A paper study needs an active Indian market session.",
        "Verify that the session is running on NSE or BSE inside its recorded lifetime.",
        "A completed NSE session is selected.",
        "A running NSE recording is still in time.",
    ),
    "guard.markets.forward.choose_a_manual_paper_account": (
        "This account cannot accept discretionary paper instructions.",
        "Check for a manual paper configuration with no account halt.",
        "An automatic account receives a manual command.",
        "The manual account is active and clear.",
    ),
    "guard.markets.forward.choose_a_position_without_a_pending_change": (
        "A second edit could overwrite a change already underway.",
        "Require a position and new stop with no outstanding exit or tightening.",
        "A second change arrives while the first is pending.",
        "One change targets an idle open position.",
    ),
    "guard.markets.forward.insufficient_market_time": (
        "The proposed study cannot complete its setup window in time.",
        "Leave more than the signal window plus three minutes before close.",
        "A five-minute window has exactly eight minutes left.",
        "Nine minutes remain.",
    ),
    "guard.markets.forward.no_fresh_two_sided_observation": (
        "Entry needs usable prices on both sides of the market.",
        "Check the latest book for eligibility after the strategy starts.",
        "An ask is missing at the decision.",
        "The eligible observed book includes both sides.",
    ),
    "guard.markets.forward.no_new_risk_available_for_this_symbol": (
        "The symbol is already committed or its entry window has closed.",
        "Check symbol usage, open risk and remaining session time.",
        "A previously used symbol requests another entry.",
        "An unused flat symbol has time remaining.",
    ),
    "guard.markets.forward.no_pending_entry": (
        "There is no waiting entry to withdraw.",
        "Cancel only an existing pending entry.",
        "The order already filled.",
        "The order is still waiting.",
    ),
    "guard.markets.forward.no_position_or_exit_already_pending": (
        "The requested exit cannot be queued for that position.",
        "Require an open position without an existing manual exit.",
        "A repeated exit targets an already queued sale.",
        "The first exit targets an open position.",
    ),
    "guard.markets.forward.only_tighten_protection_on_the_correct_side_of_the_quote": (
        "A protective change must reduce risk without triggering immediately.",
        "Keep the tighter stop strictly between the old stop and executable quote.",
        "A long stop moves from 98 to bid 100.",
        "A move from 98 to 99 stays below bid 100.",
    ),
    "guard.markets.forward.paper_entries_locked": (
        "A shared emergency control prevents a new paper entry.",
        "Check the shared emergency entry lock on submission.",
        "An entry command encounters the active stop flag.",
        "The stop flag is clear.",
    ),
    "guard.markets.forward.paper_trading_locked_after_emergency_halt": (
        "A halted paper system cannot start another forward account.",
        "Check the global emergency lock before attaching a new paper account.",
        "An emergency halt is still recorded at startup.",
        "That lock is absent at startup.",
    ),
    "guard.markets.forward.provide_sectors_for_the_whole_recording": (
        "A sector cap requires classifications for the full symbol set.",
        "Map every recorded symbol when the sector cap is below 100%.",
        "A recording has three symbols and only two have sectors.",
        "All three have sector labels.",
    ),
    "guard.markets.forward.six_active_forward_accounts_maximum": (
        "Accounts still exiting consume forward capacity.",
        "Count running and exiting forward accounts together.",
        "Five running and one exiting leave no seventh slot.",
        "Four running and one exiting leave one slot.",
    ),
    "guard.markets.forward.smt_requires_a_peer_in_this_same_recording": (
        "The comparison needs a shared recording clock.",
        "Verify every SMT or PSP peer in the attached recording.",
        "The comparison symbol is only in another recording.",
        "Both symbols occur in this recording.",
    ),
    "guard.markets.forward.this_recording_already_has_the_same_settings_under_another_version": (
        "An existing study already uses this configuration.",
        "Match an existing configuration to its original version.",
        "Version B repeats settings already bound to A.",
        "The same settings reference A.",
    ),
    "guard.markets.forward.wait_for_the_paper_worker_to_catch_up": (
        "The paper account is behind the latest recorded observation.",
        "Compare the request cursor with recorded observation count.",
        "The command cites 90 while 93 observations exist.",
        "Both counts reach 93.",
    ),
    "outcome.markets.forward.break": (
        "The quote crosses a session break.",
        "Require quote time and evaluation in one open segment.",
        "A pre-break quote is used after reopening.",
        "Both times belong to the reopened segment.",
    ),
    "outcome.markets.forward.clock": (
        "The observation clock is invalid.",
        "Require ordered integer times and age at most ten seconds.",
        "An eleven-second-old quote fails.",
        "A two-second-old ordered quote fits.",
    ),
    "outcome.markets.forward.complete": (
        "Recording ended with a flat book.",
        "Check positions at recording or session end.",
        "Recording stops after the last exit.",
        "One position remains unpriced.",
    ),
    "outcome.markets.forward.eligible": (
        "The quote passes source checks.",
        "Require an ordered fresh observed book in active hours.",
        "A fresh two-sided observation advances the clock.",
        "The same observation is repeated.",
    ),
    "outcome.markets.forward.exiting": (
        "The halted book still has exposure.",
        "Check for positions during a halt.",
        "One share remains to close.",
        "The last share is closed.",
    ),
    "outcome.markets.forward.expired": (
        "The pending entry timed out.",
        "Compare current time with its exclusive deadline.",
        "A usable quote arrives at the deadline.",
        "It arrives one second earlier.",
    ),
    "outcome.markets.forward.gap": (
        "The bar history was interrupted.",
        "Discard incomplete history and pending entries after a gap.",
        "The sequence jumps from 10:00 to 10:02.",
        "The next minute is 10:01.",
    ),
    "outcome.markets.forward.halted": (
        "The halted book is flat.",
        "Check that no positions remain.",
        "A halt completes its final reduction.",
        "The book is still exiting.",
    ),
    "outcome.markets.forward.inactive": (
        "The recording cannot support this quote.",
        "Check run state, heartbeat, deadline and recording start.",
        "The last heartbeat is 46 seconds old.",
        "A running session has a recent heartbeat.",
    ),
    "outcome.markets.forward.late_minute": (
        "The quote arrived after its minute.",
        "Compare receipt with the next minute boundary.",
        "10:00:59 arrives at 10:01:01.",
        "It arrives within 10:00.",
    ),
    "outcome.markets.forward.no_book": (
        "The observed book is incomplete.",
        "Require observed quality, a last price and valid bid and ask.",
        "The ask is missing.",
        "Last, bid and ask are valid.",
    ),
    "outcome.markets.forward.partial": (
        "The first recovered minute is incomplete.",
        "Skip the first closing bar after interruption.",
        "A bar starts halfway through recovery.",
        "The following full bar can be counted.",
    ),
    "outcome.markets.forward.peer_unavailable": (
        "A required peer is lost before entry.",
        "Recheck every peer against the evaluated minute.",
        "A paired instrument gaps before the fill.",
        "Both peers retain aligned evidence.",
    ),
    "outcome.markets.forward.reordered": (
        "An observation arrived out of order.",
        "Require a strictly newer observation and nondecreasing receipt.",
        "Two packets repeat the same observation time.",
        "The second observation is newer.",
    ),
    "outcome.markets.forward.stale_or_peer_misaligned": (
        "The comparison is late or unsynchronized.",
        "Match fresh peer bars at the exact evaluation minute.",
        "The main bar starts 10:01 but the peer starts 10:00.",
        "Both fresh bars start 10:01.",
    ),
    "outcome.markets.forward.transport_change": (
        "The recording changed transport.",
        "Clear dependent histories before comparing again.",
        "An existing bar sequence switches feed mode.",
        "The same transport continues uninterrupted.",
    ),
    "outcome.markets.forward.unpriced": (
        "The session ended with open exposure.",
        "Retain unresolved positions at recording loss or deadline.",
        "Recording ends while two shares remain.",
        "Both shares were already closed.",
    ),
    "outcome.markets.forward.warmup": (
        "The sample predates strategy start.",
        "Use the early sample only to initialize context.",
        "The quote arrives before the strategy window.",
        "The next observation is inside the window.",
    ),

    # research_backend/app/markets/portfolio.py
    "guard.markets.portfolio.choose_a_held_out_session_after_the_first_day": (
        "The comparison needs earlier sessions before the reserved evaluation period.",
        "Reserve a session present in the input after its first day.",
        "The opening day is selected as holdout.",
        "Day two is present and reserved.",
    ),
    "guard.markets.portfolio.choose_listing_evidence": (
        "The selected evidence lacks the instrument listing history.",
        "Inspect the selected receipt for dated listings.",
        "A membership-only receipt lacks listings.",
        "The receipt contains listing records.",
    ),
    "guard.markets.portfolio.duplicate_instrument_day": (
        "The same instrument would be counted twice in one session.",
        "Require one series per symbol per day.",
        "Two inputs repeat the same stock and date.",
        "The stock appears on successive dates.",
    ),
    "guard.markets.portfolio.invalid_exit_price_after_slippage": (
        "Execution costs would erase the modeled exit price.",
        "Keep adjusted exit prices positive.",
        "A sell at 5 paise with 5 paise slippage reaches zero.",
        "A sell at 10 paise retains 5 paise.",
    ),
    "guard.markets.portfolio.latency_and_displayed_size_require_forward_observations": (
        "Aggregate candles lack the timing and size needed for this simulation.",
        "Use timestamped forward books for delay and displayed depth.",
        "Minute bars request a 500 ms fill delay.",
        "A bar-only study disables latency and depth.",
    ),
    "guard.markets.portfolio.manual_paper_decisions_require_a_recording": (
        "Discretionary instructions need an observable decision sequence.",
        "Use recorded forward evidence for manual decisions.",
        "A bar replay requests manual entries.",
        "A historical automatic rule avoids manual input.",
    ),
    "guard.markets.portfolio.missing_sector_classification": (
        "The basket lacks a sector assignment needed to apply its cap.",
        "Classify every tested symbol under a binding sector cap.",
        "One holding lacks a sector under a 30% cap.",
        "All tested symbols have sectors.",
    ),
    "guard.markets.portfolio.non_contiguous_session": (
        "The bar sequence differs from the declared trading segments.",
        "Match the M1 grid for every scheduled segment.",
        "A required 10:01 candle is absent.",
        "Only the declared exchange break is omitted.",
    ),
    "guard.markets.portfolio.run_exchanges_separately": (
        "A replay is restricted to one exchange calendar.",
        "Use one exchange throughout the portfolio replay.",
        "A single run mixes NSE and BSE histories.",
        "Every session uses NSE.",
    ),
    "guard.markets.portfolio.select_a_membership_receipt": (
        "The evidence lacks the dates when each instrument belonged to the basket.",
        "Choose a receipt with membership intervals.",
        "The selected data contains listings alone.",
        "The receipt supplies membership periods.",
    ),
    "guard.markets.portfolio.session_has_no_matching_dated_isin_evidence": (
        "The recorded symbol cannot be tied to a verified listing on that date.",
        "Match listing date, venue and provider instrument evidence.",
        "The archived ISIN differs from the effective listing.",
        "The dated Upstox equity key matches the listing.",
    ),
    "guard.markets.portfolio.smt_requires_the_same_provider_on_both_instruments": (
        "The comparison would mix different sources on the same day.",
        "Keep same-day peer observations on one provider.",
        "The two SMT legs come from different providers.",
        "A single provider supplies both legs.",
    ),
    "guard.markets.portfolio.use_cash_equity_m1_trade_history": (
        "The portfolio study requires minute bars from actual equity trades.",
        "Require Indian exchange trade bars.",
        "An FX quote series is supplied.",
        "An NSE M1 trade series passes this check.",
    ),
    "outcome.markets.portfolio.base_signal": (
        "The primary signal test failed.",
        "Inspect the selected base pattern after its filters.",
        "A trend rule sees equal fast and slow values.",
        "The trend satisfies the directional comparison.",
    ),
    "outcome.markets.portfolio.budget": (
        "No whole unit fits the allocation.",
        "Check available capacity after all sizing limits.",
        "The budget cannot cover one share.",
        "One share fits with charges.",
    ),
    "outcome.markets.portfolio.depth": (
        "Displayed capacity limits the fill.",
        "Compare sized quantity with available units.",
        "Only 6 of 10 shares are available.",
        "Depth covers all 10.",
    ),
    "outcome.markets.portfolio.entry": (
        "An opening fill was recorded.",
        "Use the confirmed quantity and entry charges.",
        "Six shares fill and incur an entry cost.",
        "A blocked proposal buys nothing.",
    ),
    "outcome.markets.portfolio.filter": (
        "A configured numeric filter failed.",
        "Compare the calculated ratio with its declared threshold.",
        "A minimum 10 bps move sees 8 bps.",
        "The move reaches 12 bps.",
    ),
    "outcome.markets.portfolio.gap": (
        "The lookback contains a missing minute.",
        "Require consecutive M1 times before the signal.",
        "09:16 is missing between 09:15 and 09:17.",
        "All three bars exist.",
    ),
    "outcome.markets.portfolio.gate_data_missing": (
        "A gate has no usable result.",
        "Check each structural input for missing evidence.",
        "A required detector returns unknown.",
        "Every detector returns a definite result.",
    ),
    "outcome.markets.portfolio.half": (
        "A partial exit takes half the holding.",
        "At one risk distance reduce eligible quantity by half rounded down.",
        "Five shares reduce by two at the threshold.",
        "One share cannot be split in two.",
    ),
    "outcome.markets.portfolio.halt": (
        "A forced exit was requested.",
        "Use the opening price when forced to unwind.",
        "An outstanding position is forced out on the next open.",
        "Normal management continues without the force flag.",
    ),
    "outcome.markets.portfolio.insufficient_data": (
        "The session lacks usable evidence.",
        "Check continuity, peer alignment and lookback length.",
        "Five bars cannot provide five prior bars and a decision.",
        "Six complete bars cover that count.",
    ),
    "guard.markets.forward.saved_research_screens_apply_to_historical_tests_only": (
        "The selected strategy uses a historical stock screen.",
        "Use replay or a historical simulation to check the screen at the session open.",
        "A forward paper run requests a saved financial screen and is blocked.",
        "A historical run can evaluate the saved screen against dated evidence.",
    ),
    "outcome.markets.portfolio.screen_excluded": (
        "The stock failed the saved screen at the session open.",
        "Check the screen revision and the data available at the opening cutoff.",
        "Debt to equity was 1.3 when the screen required less than 1.",
        "An unavailable debt balance leaves the condition unknown.",
    ),
    "outcome.markets.portfolio.invalidated": (
        "An invalidation gate blocked the idea.",
        "Check cancellation predicates after establishing structure.",
        "The cancellation pattern is true.",
        "The cancellation pattern is false.",
    ),
    "outcome.markets.portfolio.opening_missing": (
        "The opening reference is incomplete.",
        "Verify the start and spacing of opening bars.",
        "An expected 09:15 range begins at 09:16.",
        "The first bar starts at 09:15.",
    ),
    "outcome.markets.portfolio.peer_misaligned": (
        "The peer series does not align.",
        "Match peer bars at the same cutoff.",
        "The peer lacks the last required minute.",
        "Both series end on the required minute.",
    ),
    "outcome.markets.portfolio.session_end": (
        "The position reached the session boundary.",
        "Use the final close if no earlier exit takes priority.",
        "An open trade survives through the last bar.",
        "Its stop already closed it.",
    ),
    "outcome.markets.portfolio.side_or_vwap": (
        "The VWAP direction is absent or disallowed.",
        "Compare the close with prior volume-weighted typical price and allowed side.",
        "A buy-only study closes below VWAP.",
        "Its close is above VWAP.",
    ),
    "outcome.markets.portfolio.signal": (
        "The configured directional checks passed.",
        "Inspect the side, base signal, filters and structural gates.",
        "A bullish setup clears every enabled gate.",
        "One required gate fails.",
    ),
    "outcome.markets.portfolio.stop": (
        "Price reached protection within the bar.",
        "Check the adverse extreme after testing the opening price.",
        "A long opens above stop 99 then trades down to 98.",
        "The low holds at 99.1.",
    ),
    "outcome.markets.portfolio.stop_gap": (
        "The opening price reached or crossed protection.",
        "Use the adverse open before adding modeled costs.",
        "A long stop at 99 faces an open at 97.",
        "An open at 100 stays above protection.",
    ),
    "outcome.markets.portfolio.structure": (
        "The structure gate rejects the setup.",
        "Combine required predicates and the configured expression.",
        "A required break is false.",
        "All required predicates and the expression pass.",
    ),
    "outcome.markets.portfolio.target": (
        "Price reached the planned objective.",
        "Limit the modeled favorable exit to the target level.",
        "A long opens at 104 above target 103 and uses 103 before costs.",
        "The high reaches only 102.",
    ),
    "outcome.markets.portfolio.volume": (
        "The volume requirement failed.",
        "Compare current volume with the configured fraction of prior average.",
        "Volume 80 misses a 100% threshold on average 100.",
        "Volume 100 reaches it.",
    ),
    "outcome.markets.portfolio.warmup": (
        "The signal lacks preceding bars.",
        "Require more bars than the configured lookback.",
        "Five bars with a five-bar window leave no separate decision.",
        "The sixth bar supplies a decision.",
    ),

    # research_backend/app/markets/quote_routing.py
    "alert.midpoint_gap": (
        "Fresh broker midpoints diverged.",
        "Require observations within five seconds and a gap strictly above the pip or basis-point threshold.",
        "A gap of 2 pips exceeds a 1-pip alert.",
        "A gap of exactly 1 pip does not fire it.",
    ),

    # research_backend/app/markets/studies.py
    "guard.markets.studies.gap_before_the_decision_signal_withheld": (
        "Missing minutes make the opening comparison unreliable.",
        "Check one-minute continuity from the opening bar.",
        "The 09:17 candle follows 09:15 directly.",
        "09:16 is present between them.",
    ),
    "guard.markets.studies.invalid_modeled_price": (
        "The friction model cannot preserve a positive execution price.",
        "Keep entry, stop and target above modeled friction.",
        "The lowest modeled level equals friction.",
        "Every level exceeds friction.",
    ),
    "guard.markets.studies.opening_range_is_missing": (
        "The first fifteen bars and a later test bar are required.",
        "Start at session open with at least 16 bars.",
        "Only 15 opening bars are available.",
        "The opening 15 and a decision bar are present.",
    ),
    "guard.markets.studies.reduce_maximum_quantity_for_exact_accounting_at_this_price_scale": (
        "The proposed size would exceed the exact arithmetic budget.",
        "Bound maximum adjusted price times quantity by 2 raised to 51.",
        "At a fixed price the requested product exceeds that bound.",
        "A smaller quantity keeps the product within bounds.",
    ),
    "guard.markets.studies.reference_replay_only_this_source_does_not_support_paper_fills": (
        "This price series is available only as a reference.",
        "Check for an index basis or a Dukascopy mirror before modeling fills.",
        "An index series is selected for execution.",
        "An eligible traded series clears this check.",
    ),
    "guard.markets.studies.select_a_decision_candle": (
        "The chosen candle lies outside the available series.",
        "Keep the manual decision index inside the bar series.",
        "Index 10 addresses a series of ten bars.",
        "Index 9 addresses its final bar.",
    ),
    "guard.markets.studies.the_opening_range_requires_indian_trade_volume_not_quote_counts": (
        "A count of quote updates cannot establish traded volume.",
        "Require Indian trade-based volume for the opening range.",
        "An FX quote count is passed as volume.",
        "An Indian traded-volume series is supplied.",
    ),
    "outcome.markets.studies.closed": (
        "The replay completed an exit.",
        "Use modeled gross result minus both transaction charges.",
        "Gross 100 and costs 12 leave 88.",
        "An entry without exit has no final net.",
    ),
    "outcome.markets.studies.invalid_price": (
        "The modeled exit price is unusable.",
        "Require a positive exit after friction.",
        "An adverse adjustment reduces the exit to zero.",
        "A positive adjusted price remains.",
    ),
    "outcome.markets.studies.missing_minute": (
        "The post-entry history has a hole.",
        "Require one-minute spacing through exit.",
        "The next bar is two minutes later.",
        "The next bar starts exactly one minute later.",
    ),
    "outcome.markets.studies.no_entry_quote": (
        "There is no next-minute entry price.",
        "Require the immediately following bar after a decision.",
        "The decision is the last available candle.",
        "A bar opens one minute later.",
    ),
    "outcome.markets.studies.no_signal": (
        "The study found no entry condition.",
        "Inspect the signal result before sizing.",
        "The opening range never breaks as required.",
        "An eligible break occurs.",
    ),
    "outcome.markets.studies.risk_blocked": (
        "Risk sizing yields zero units.",
        "Include planned loss and charges in sizing.",
        "The smallest supported trade exceeds the budget.",
        "One unit fits.",
    ),
    "outcome.markets.studies.session_end": (
        "The final scheduled minute closed the trade.",
        "Use the last session close after higher-priority exits.",
        "A 15:29 bar ends at a 15:30 close.",
        "A 15:28 bar ends too early.",
    ),
    "outcome.markets.studies.session_incomplete": (
        "The series ended before a final exit.",
        "Require a stop, target or actual terminal minute.",
        "The tape ends 15 minutes before close with open risk.",
        "The terminal minute is present.",
    ),
    "outcome.markets.studies.stop": (
        "Price reached protection within the bar.",
        "Check the adverse extreme after testing the opening price.",
        "A long opens above stop 99 then trades down to 98.",
        "The low holds at 99.1.",
    ),
    "outcome.markets.studies.stop_gap": (
        "The opening price reached or crossed protection.",
        "Use the adverse open before adding modeled costs.",
        "A long stop at 99 faces an open at 97.",
        "An open at 100 stays above protection.",
    ),
    "outcome.markets.studies.target": (
        "Price reached the planned objective.",
        "Limit the modeled favorable exit to the target level.",
        "A long opens at 104 above target 103 and uses 103 before costs.",
        "The high reaches only 102.",
    ),
    "outcome.markets.studies.unpriced": (
        "An entered trade lacks a verified exit.",
        "Leave net unresolved until there is an exit price.",
        "The replay stops with missing post-entry data.",
        "A verified exit completes the trade.",
    ),

    # research_backend/app/markets/tickets.py
    "guard.markets.tickets.a_recent_two_sided_quote_is_required": (
        "The practice ticket cannot rely on this observation.",
        "Require observed quality and age from zero to five seconds.",
        "The observed book is six seconds old.",
        "The book is four seconds old.",
    ),
    "guard.markets.tickets.invalid_practice_price_bound_stop_or_target": (
        "The planned levels do not form a valid directional trade.",
        "Check the directional bound, target and stop against both sides.",
        "A buy stop equals the current bid.",
        "The stop is below bid and target above a valid buy bound.",
    ),
    "guard.markets.tickets.limit_price_is_off_the_instrument_tick_grid": (
        "The instrument only accepts discrete price increments.",
        "Check that scaled price is a multiple of tick size.",
        "A five-paise tick rejects 103 paise.",
        "105 paise aligns.",
    ),
    "guard.markets.tickets.order_preparation_disabled_in_server_settings": (
        "Server permission prevents preparing this request.",
        "Check the server permission before preparing a ticket.",
        "The venue is disabled in settings.",
        "The venue passes this permission check.",
    ),
    "guard.markets.tickets.planned_stop_loss_exceeds_the_practice_budget_gap_risk_is_additional": (
        "Even the planned stop exceeds the allowed loss before any gap.",
        "Compare price-to-stop distance times units with the practice cap.",
        "A planned loss of $11 exceeds a $10 cap.",
        "A planned $9 loss fits before any gap.",
    ),
    "guard.markets.tickets.practice_account_must_be_flat_with_no_pending_orders": (
        "Existing account exposure prevents a new practice ticket.",
        "Check open trades and outstanding orders independently.",
        "No trades are open but one order remains.",
        "Both counts are zero.",
    ),
    "guard.markets.tickets.practice_orders_require_a_stop_and_target": (
        "The requested exit plan is incomplete.",
        "Require both protective levels.",
        "The practice request omits its target.",
        "Both stop and target are present.",
    ),
    "guard.markets.tickets.practice_orders_support_eurusd_and_gbpusd": (
        "This instrument falls outside the practice pair list.",
        "Check the practice pair against the supported pair list.",
        "AUDUSD is outside this list.",
        "EURUSD passes this symbol check.",
    ),
    "guard.markets.tickets.practice_quantity_exceeds_server_limit": (
        "The proposed size exceeds the server’s unit allowance.",
        "Compare requested units with the practice ceiling.",
        "2,000 units exceed a 1,000-unit ceiling.",
        "1,000 units match the ceiling.",
    ),
    "guard.markets.tickets.price_is_more_than_0_5_from_the_quote": (
        "The requested bound is too far from the executable side.",
        "Measure absolute deviation from the buy ask or sell bid.",
        "A 0.6% deviation breaches the bound.",
        "Exactly 0.5% fits.",
    ),
    "guard.markets.tickets.require_a_non_mt4_usd_practice_account": (
        "The account currency or platform is unsupported for this practice check.",
        "Check account currency and the MT4 account marker.",
        "A practice account uses EUR.",
        "A USD practice account has no MT4 marker.",
    ),
    "guard.markets.tickets.spread_exceeds_the_desk_limit": (
        "The distance between bid and ask is too large for the quoted price.",
        "Compare spread with 25 basis points of the side-specific reference.",
        "A 30 bps spread breaches the ceiling.",
        "A 20 bps spread fits.",
    ),

    # research_backend/app/markets/validation.py
    "alert.deterioration": (
        "The performance comparison has deteriorated.",
        "Check that the eligible comparison delta is negative.",
        "Expectancy falls from 20 to 10 in the same units.",
        "An unchanged expectancy has zero delta.",
    ),

    # research_backend/app/midnight_adaptive.py
    "outcome.midnight_adaptive.conflicting_plans": (
        "Simultaneous plans disagree.",
        "Compare branch, entry, stop and target at the same decision.",
        "Two otherwise qualified paths choose different stops.",
        "All paths agree on all four fields.",
    ),

    # research_backend/app/midnight_cohort.py
    "outcome.midnight_cohort.adverse_spread_history": (
        "Earlier spread outcomes veto this case.",
        "Read the historical spread cohort available before this day.",
        "The earlier spread bucket carries a veto.",
        "The same gate reports no veto.",
    ),
    "outcome.midnight_cohort.sweep_already_used": (
        "The sweep has already been used.",
        "Check prior branch and arm combinations.",
        "A second candidate cites the same used arm.",
        "A fresh unused sweep has another arm.",
    ),

    # research_backend/app/midnight_continuation.py
    "outcome.midnight_continuation.adverse_spread_history": (
        "Earlier spread outcomes veto this case.",
        "Read the historical spread cohort available before this day.",
        "The earlier spread bucket carries a veto.",
        "The same gate reports no veto.",
    ),
    "outcome.midnight_continuation.break_not_held": (
        "The breakout lost its hold.",
        "Check the post-break evidence before admitting an extra setup.",
        "The break fails the hold test.",
        "Price maintains the required break.",
    ),
    "outcome.midnight_continuation.insufficient_entry_support": (
        "The additional entry lacks enough support.",
        "Require both retest and continuation estimates at or above their own backgrounds.",
        "Retest support clears its baseline but continuation is slightly below.",
        "Both estimates meet their baselines.",
    ),
    "outcome.midnight_continuation.invalid_features": (
        "The forecast lacks valid inputs.",
        "Require a complete feature vector before estimating support.",
        "One required coordinate cannot be calculated.",
        "The vector is complete.",
    ),
    "outcome.midnight_continuation.low_retest_support": (
        "A retest is poorly supported.",
        "Compare the one-sided upper estimate with background retest frequency.",
        "The upper estimate is 30% against 50% background.",
        "An upper estimate of 55% clears that veto.",
    ),
    "outcome.midnight_continuation.sweep_already_used": (
        "The sweep has already been used.",
        "Check prior branch and arm combinations.",
        "A second candidate cites the same used arm.",
        "A fresh unused sweep has another arm.",
    ),
    "outcome.midnight_continuation.weak_continuation": (
        "Follow-through is poorly supported.",
        "Compare the continuation upper estimate with its background frequency.",
        "An upper estimate of 25% is below 40% background.",
        "An upper estimate of 45% avoids that veto.",
    ),

    # research_backend/app/midnight_detector.py
    "outcome.midnight_detector.arm_extreme_breached": (
        "Price crossed the armed extreme.",
        "Check the wick against the stored boundary for the side.",
        "A long setup armed at a low of 100 trades at 99.",
        "The next low stays above 100.",
    ),
    "outcome.midnight_detector.insufficient_session_time": (
        "The decision reaches session close.",
        "Require decision time strictly before close.",
        "A signal completes exactly at close.",
        "It completes five minutes earlier.",
    ),
    "outcome.midnight_detector.missing_minute": (
        "The minute sequence is incomplete.",
        "Mark unresolved paths when a required minute is missing.",
        "10:01 is missing between 10:00 and 10:02.",
        "All three minutes are present.",
    ),
    "outcome.midnight_detector.missing_or_conflicting_bias": (
        "The direction lacks matching bias.",
        "Require bias to agree with the proposed side.",
        "A short candidate meets bullish bias.",
        "Both directions are short.",
    ),
    "outcome.midnight_detector.no_15m_reaction": (
        "The required quarter-hour reaction is absent.",
        "Match an eligible touched M15 zone and directional close.",
        "The bullish close remains inside the zone.",
        "It closes above the touched bullish zone.",
    ),
    "outcome.midnight_detector.no_bound_3m_gap": (
        "No timely three-minute gap belongs to the break.",
        "Check the permitted gap window around the structure shift.",
        "The allowed window ends with no matching gap.",
        "A correctly linked gap forms within it.",
    ),
    "outcome.midnight_detector.no_displacement": (
        "The break lacks displacement.",
        "Inspect the impulse test against prior bars.",
        "A small break misses its impulse threshold.",
        "A qualifying impulse clears it.",
    ),
    "outcome.midnight_detector.no_sweep": (
        "The named level lacks a qualifying sweep.",
        "Check both the excursion and the required reclaim.",
        "A long setup trades below the level and stays below.",
        "It sweeps below then closes back above.",
    ),
    "outcome.midnight_detector.no_time_for_m3_confirmation": (
        "There is no time for another M3 confirmation.",
        "Require the next three-minute completion before session close.",
        "Only two minutes remain.",
        "Four minutes remain.",
    ),
    "outcome.midnight_detector.no_unbroken_swing": (
        "There is no suitable intact pivot.",
        "Find an eligible unbroken swing when arming.",
        "All candidate pivots have already broken.",
        "One qualifying pivot remains intact.",
    ),
    "outcome.midnight_detector.session_end": (
        "A pending detector path expired at close.",
        "Check whether the setup completed before the session ended.",
        "The candidate is still waiting when the session closes.",
        "The candidate qualified earlier.",
    ),
    "outcome.midnight_detector.stale_or_wide_quote": (
        "The quote fails the freshness or width test.",
        "Require a quote within both age and spread limits.",
        "Spread 4 exceeds a cap of 3.",
        "A fresh quote has spread 2.",
    ),
    "outcome.midnight_detector.sweep_extreme_breached": (
        "The sequential sweep failed before reaction.",
        "Check the extreme while the reaction is pending.",
        "A new low breaks the long sweep low before reaction.",
        "The original low holds through reaction.",
    ),
    "outcome.midnight_detector.volume_not_above_median": (
        "Activity did not exceed its median.",
        "Require a strict increase over the reference median.",
        "Count 12 equals the median of 12.",
        "Count 13 exceeds 12.",
    ),
    "outcome.midnight_detector.volume_unavailable": (
        "The volume baseline is unavailable.",
        "Require enough prior data for the median.",
        "Earlier observations cannot establish a median.",
        "Historical observations supply one.",
    ),

    # research_backend/app/midnight_execution.py
    "outcome.midnight_execution.exhausted_target": (
        "Price used too much of the target distance.",
        "Compare directional progress with the configured fraction before entry.",
        "Progress is 80% with a 75% cutoff.",
        "Progress is only 60%.",
    ),
    "outcome.midnight_execution.no_retest": (
        "No eligible entry filled before the end.",
        "Review the full quote path for an executable retest.",
        "The buy ask stays above the planned entry all session.",
        "An eligible ask reaches the entry in time.",
    ),
    "outcome.midnight_execution.pair_busy": (
        "The pair is still occupied.",
        "Activation must be later than the release timestamp.",
        "A second setup activates at the exact release time.",
        "It activates one second later.",
    ),
    "outcome.midnight_execution.quote_gap": (
        "Quote continuity was lost.",
        "Compare consecutive quote times with the gap tolerance.",
        "A six-second gap exceeds a five-second limit.",
        "The interval is four seconds.",
    ),
    "outcome.midnight_execution.session_end": (
        "Entry time has ended.",
        "Reject unfilled entries at or after close.",
        "The first usable quote arrives at close.",
        "It arrives a minute earlier.",
    ),
    "outcome.midnight_execution.spread_gate": (
        "The entry spread is too costly.",
        "Check both absolute width and spread as a share of risk.",
        "Spread 3 consumes 30% of risk 10 against a 20% cap.",
        "Spread 1 meets that fraction.",
    ),
    "outcome.midnight_execution.stale_quote": (
        "The waiting quote aged beyond its limit.",
        "Check strict pre-entry age even before the wider gap limit.",
        "A three-second wait exceeds a two-second freshness cap.",
        "The next quote arrives after one second.",
    ),
    "outcome.midnight_execution.stop": (
        "The executable exit quote reached the stop.",
        "Use the observed adverse exit price.",
        "A long stop at 99 meets bid 98.8 and exits at 98.8.",
        "Bid stays at 99.1.",
    ),
    "outcome.midnight_execution.stop_before_fill": (
        "The setup failed before a position existed.",
        "Test the stop boundary before recording entry.",
        "The exit-side quote breaches the stop before entry.",
        "The protective level remains intact.",
    ),
    "outcome.midnight_execution.target": (
        "The executable quote reached the target.",
        "Credit the planned target when the exit quote reaches it.",
        "A long bid reaches 103 against target 102 and credits 102.",
        "Only the ask reaches 102.",
    ),
    "outcome.midnight_execution.thesis_exit": (
        "The entry thesis failed after a fill.",
        "Check the completed boundary while holding exposure.",
        "A long position sees a close below the far gap edge.",
        "The close holds above both invalidation levels.",
    ),
    "outcome.midnight_execution.thesis_invalid": (
        "The entry thesis failed before a fill.",
        "Recheck the gap and sweep evidence before entry.",
        "A long candidate closes below its sweep low while waiting.",
        "Both supporting levels still hold.",
    ),
    "outcome.midnight_execution.time_exit": (
        "Session time forced the open position out.",
        "Use the executable quote at the closing boundary.",
        "A position is still open at the deadline.",
        "The position already hit target earlier.",
    ),

    # research_backend/app/midnight_neighbours.py
    "outcome.midnight_neighbours.adverse_history": (
        "Comparable history vetoes the candidate.",
        "Check prior neighbour evidence for a veto.",
        "The matched prior cases trigger the veto.",
        "The veto is clear.",
    ),
    "outcome.midnight_neighbours.insufficient_history": (
        "An additional setup lacks historical support.",
        "Require enough usable earlier neighbours.",
        "The matched history falls short of required support.",
        "Comparable prior observations establish support.",
    ),
    "outcome.midnight_neighbours.sweep_already_used": (
        "The sweep has already been used.",
        "Check prior branch and arm combinations.",
        "A second candidate cites the same used arm.",
        "A fresh unused sweep has another arm.",
    ),

    # research_backend/app/midnight_normalized.py
    "outcome.midnight_normalized.slot_history_unavailable": (
        "The time-slot reference is missing.",
        "Check whether earlier sessions cover this slot.",
        "No earlier matching slot is available.",
        "Earlier sessions supply a valid reference.",
    ),
    "outcome.midnight_normalized.volume_not_above_median": (
        "Activity did not exceed its median.",
        "Require a strict increase over the reference median.",
        "Count 12 equals the median of 12.",
        "Count 13 exceeds 12.",
    ),
    "outcome.midnight_normalized.volume_not_above_slot_median": (
        "Activity is weak for this time of day.",
        "Compare with the median for the matching slot.",
        "A count of 18 misses its slot median of 20.",
        "A count of 21 exceeds that median.",
    ),
    "outcome.midnight_normalized.volume_unavailable": (
        "The volume baseline is unavailable.",
        "Require enough prior data for the median.",
        "Earlier observations cannot establish a median.",
        "Historical observations supply one.",
    ),

    # research_backend/app/midnight_policy.py
    "outcome.midnight_policy.insufficient_reward": (
        "The directional target offers too little reward.",
        "Divide target distance by positive risk.",
        "Gain 15 and risk 10 miss a 2R floor.",
        "Gain 20 meets that floor.",
    ),
    "outcome.midnight_policy.invalid_risk": (
        "The stop creates no positive risk distance.",
        "Check entry minus stop for longs and the reverse for shorts.",
        "A long stop equals entry 100.",
        "A stop at 99 gives one unit of risk.",
    ),
    "outcome.midnight_policy.news_blackout": (
        "Published high-impact news overlaps the exclusion window.",
        "Check either currency including both window endpoints.",
        "A relevant high-impact event falls exactly at the upper bound.",
        "It falls one minute beyond the window.",
    ),
    "outcome.midnight_policy.no_target": (
        "No directional target is available.",
        "Keep only targets beyond the entry in the intended direction.",
        "All long targets lie below entry.",
        "One target lies above entry.",
    ),
    "outcome.midnight_policy.size_below_minimum": (
        "Calculated size falls below the minimum.",
        "Compare rounded units with the configured floor.",
        "500 units miss a minimum of 1,000.",
        "1,000 units meet the floor.",
    ),
    "outcome.midnight_policy.spread_risk": (
        "Spread takes too much of the planned risk.",
        "Divide spread by risk before checking the cap.",
        "Spread 3 over risk 10 exceeds 20%.",
        "Spread 2 equals 20%.",
    ),
    "outcome.midnight_policy.stop_too_far": (
        "The stop distance exceeds its ceiling.",
        "Compare risk points with the allowed maximum.",
        "Risk 51 points exceeds a limit of 50.",
        "Risk 50 fits.",
    ),
    "outcome.midnight_policy.unknown_calendar": (
        "News coverage cannot be verified.",
        "Require timely published coverage of the full exclusion window for both currencies.",
        "Only USD coverage exists for EURUSD.",
        "Both EUR and USD coverage extend beyond the window.",
    ),

    # research_backend/app/midnight_quality.py
    "outcome.midnight_quality.low_quote_continuity": (
        "Execution quality vetoes the setup.",
        "Inspect the historical quote-continuity assessment.",
        "Prior quote gaps trigger the quality veto.",
        "The continuity check clears the setup.",
    ),

    # research_backend/app/midnight_reference.py
    "outcome.midnight_reference.arm_extreme_breached": (
        "Price crossed the armed extreme.",
        "Check the wick against the stored boundary for the side.",
        "A long setup armed at a low of 100 trades at 99.",
        "The next low stays above 100.",
    ),
    "outcome.midnight_reference.missing_or_conflicting_bias": (
        "The direction lacks matching bias.",
        "Require bias to agree with the proposed side.",
        "A short candidate meets bullish bias.",
        "Both directions are short.",
    ),
    "outcome.midnight_reference.no_displacement": (
        "The break lacks displacement.",
        "Inspect the impulse test against prior bars.",
        "A small break misses its impulse threshold.",
        "A qualifying impulse clears it.",
    ),
    "outcome.midnight_reference.stale_or_wide_quote": (
        "The quote fails the freshness or width test.",
        "Require a quote within both age and spread limits.",
        "Spread 4 exceeds a cap of 3.",
        "A fresh quote has spread 2.",
    ),

    # research_backend/app/midnight_regime.py
    "outcome.midnight_regime.adverse_regime_history": (
        "Similar market conditions performed poorly.",
        "Check the prior history for the identified regime.",
        "The same regime carries an adverse flag.",
        "The regime has no adverse flag.",
    ),
    "outcome.midnight_regime.insufficient_regime_history": (
        "The market regime cannot be estimated.",
        "Require earlier observations that identify the environment.",
        "Available history yields an unknown regime.",
        "Prior data establishes a known regime.",
    ),
    "outcome.midnight_regime.low_liquidity": (
        "The environment is classified as thin.",
        "Read the liquidity classification before adding the setup.",
        "The environment is marked low liquidity.",
        "A normal liquidity classification clears this gate.",
    ),

    # research_backend/app/ops_backup.py
    "alert.notice.operations": (
        "A backup attempt reported its status.",
        "Read the day, status and detail in the operations notice.",
        "A completed attempt reports its outcome.",
        "A claim alone cannot establish backup success.",
    ),

    # research_backend/app/portfolio_engine.py
    "guard.portfolio_engine.a_position_change_is_already_pending": (
        "The requested edit conflicts with a queued change or account halt.",
        "Check for pending changes and account halt before tightening.",
        "A new protection edit overlaps an exit request.",
        "The position has no queued change and the account is running.",
    ),
    "guard.portfolio_engine.entries_disabled": (
        "The session is closed to new exposure.",
        "Check the halt state and session deadline.",
        "An order is submitted at the session end.",
        "The active account is still within its session.",
    ),
    "guard.portfolio_engine.instrument_already_has_an_order_or_position": (
        "A second request would overlap an existing commitment.",
        "Check both open orders and positions for the symbol.",
        "A second EURUSD request overlaps a pending order.",
        "EURUSD has neither a pending order nor a position.",
    ),
    "guard.portfolio_engine.instrument_outside_this_session": (
        "The symbol has no price feed in this replay.",
        "Check the session quote roster.",
        "A GBPUSD order reaches an EURUSD-only session.",
        "EURUSD belongs to that session.",
    ),
    "guard.portfolio_engine.invalid_reduction_or_exit_already_requested": (
        "The requested exit could conflict with an earlier exit or exceed available units.",
        "Limit reductions to the position with no earlier exit queued.",
        "A 3,000-unit reduction exceeds a 2,000-unit position.",
        "A single 1,000-unit request fits.",
    ),
    "guard.portfolio_engine.order_or_position_no_longer_active": (
        "The selected identifier is no longer in the active book.",
        "Resolve the original ID against the active order or position set.",
        "A cancellation arrives after the order filled.",
        "Its order ID is still pending.",
    ),
    "guard.portfolio_engine.threshold_already_crossed_at_submission": (
        "A pending order must begin on the waiting side of its trigger.",
        "Test a pending threshold against the current bid or ask.",
        "A buy limit is already reachable at the ask.",
        "The ask remains above the buy limit.",
    ),
    "guard.portfolio_engine.tighten_at_least_one_level_without_crossing_the_executable_price_or_widening_either_level": (
        "A valid adjustment makes protection stricter while keeping levels executable.",
        "Keep both levels on their respective sides and tighten at least one.",
        "A long stop moves from 99 to 98.",
        "With bid 101 it moves from 99 to 100 and target stays at 103.",
    ),
    "outcome.portfolio_engine.cancel": (
        "A pending order was removed.",
        "Find its order ID and cancellation reason.",
        "An unfilled order expires and is withdrawn.",
        "A position was already filled.",
    ),
    "outcome.portfolio_engine.close": (
        "The final position units exited.",
        "Check remaining size after execution.",
        "The last 1,000 units are sold.",
        "1,000 of 2,000 units remain open.",
    ),
    "outcome.portfolio_engine.complete": (
        "The replay completed.",
        "Require terminal evidence for open exposure.",
        "The session ends with all exposures accounted for.",
        "An open position lacks a terminal quote.",
    ),
    "outcome.portfolio_engine.daily_loss": (
        "The daily loss threshold was reached.",
        "Compare loss with the day-opening equity allowance.",
        "A loss of 100 reaches 1% of 10,000.",
        "A loss of 90 remains below it.",
    ),
    "outcome.portfolio_engine.decision": (
        "A strategy decision was recorded.",
        "Inspect the saved version, state and trace.",
        "A waiting signal generates a decision record.",
        "A quote update alone provides no evaluation.",
    ),
    "outcome.portfolio_engine.drawdown": (
        "Equity drawdown reached its cap.",
        "Measure from the account peak.",
        "A decline from 10,000 to 9,500 reaches 5%.",
        "Equity 9,600 remains above that floor.",
    ),
    "outcome.portfolio_engine.entry": (
        "An order opened a position.",
        "Check the actual opening fill.",
        "A valid quote fills 1,000 units.",
        "The order is still waiting.",
    ),
    "outcome.portfolio_engine.exit_request": (
        "An exit was requested.",
        "Read the requested quantity before checking fills.",
        "A request covers 1,000 of 2,000 units.",
        "No change was requested.",
    ),
    "outcome.portfolio_engine.expired": (
        "A pending order reached its own expiry.",
        "Compare expiry with the session end.",
        "A 10:15 deadline passes before the noon close.",
        "An order expiring at noon uses the session boundary.",
    ),
    "outcome.portfolio_engine.halt": (
        "A halt was recorded.",
        "Inspect the first reason set on the account.",
        "A daily breach records a halt.",
        "A rejected order alone leaves the account running.",
    ),
    "outcome.portfolio_engine.manual": (
        "A manual action caused the change.",
        "Match the event to the operator command.",
        "A manual cancellation names the active order.",
        "Time expiry removes it automatically.",
    ),
    "outcome.portfolio_engine.margin": (
        "Margin or equity is exhausted.",
        "Check nonpositive equity or negative free margin.",
        "Free margin reaches minus one.",
        "Positive equity and zero free margin avoid this specific trigger.",
    ),
    "outcome.portfolio_engine.operator": (
        "The operator stopped the account.",
        "Match the halt to the command history.",
        "A manual HALT command is recorded.",
        "A drawdown halt has its own reason.",
    ),
    "outcome.portfolio_engine.partial_target": (
        "A partial profit level was reached.",
        "Apply the configured fraction in whole 1,000-unit steps.",
        "Half of 4,000 closes at the partial level.",
        "The partial threshold remains untouched.",
    ),
    "outcome.portfolio_engine.protect": (
        "Protection was applied.",
        "Check the updated levels in the position event.",
        "A confirmed change raises a long stop.",
        "A request is still pending.",
    ),
    "outcome.portfolio_engine.protect_request": (
        "A protection change is queued.",
        "Compare requested levels with current levels and price.",
        "A tighter stop is awaiting the next eligible quote.",
        "A rejected widening creates no request.",
    ),
    "outcome.portfolio_engine.reduce": (
        "Part of a position exited.",
        "Check executed size against remaining exposure.",
        "1,000 of 3,000 units exit.",
        "All 3,000 exit together.",
    ),
    "outcome.portfolio_engine.reject": (
        "The submission failed validation.",
        "Read the recorded order and specific rejection reason.",
        "A duplicate symbol order is refused.",
        "An eligible order joins the pending book.",
    ),
    "outcome.portfolio_engine.session_end": (
        "The scheduled endpoint was reached.",
        "Check outstanding orders and positions against the end timestamp.",
        "An unfilled order reaches the session end.",
        "An earlier order-specific expiry applies.",
    ),
    "outcome.portfolio_engine.stop_loss": (
        "The executable price reached the stop.",
        "Compare the long bid or short ask against protection.",
        "A long bid reaches the stop.",
        "The bid remains above it.",
    ),
    "outcome.portfolio_engine.submit": (
        "The account accepted a pending order.",
        "Look for a later fill or cancellation.",
        "The request joins the order book.",
        "Validation rejects the request.",
    ),
    "outcome.portfolio_engine.take_profit": (
        "The executable price reached the target.",
        "Compare directional exit price with the target.",
        "A long bid reaches 102 against target 102.",
        "Only the ask reaches 102.",
    ),
    "outcome.portfolio_engine.time_exit": (
        "The holding time limit elapsed.",
        "Compare quote time with opening time plus allowed seconds.",
        "A position reaches its 300-second limit.",
        "Only 299 seconds have passed.",
    ),
    "outcome.portfolio_engine.utc_day": (
        "The daily equity anchor changed.",
        "Use marked equity at the UTC day transition.",
        "Midnight UTC establishes a new day-open value.",
        "A local date change before midnight UTC does not reset it.",
    ),

    # research_backend/app/portfolio_risk.py
    "guard.portfolio_risk.invalid_entry_or_protective_level": (
        "Modeled slippage leaves too little room for a valid level.",
        "Keep entry, stop and target above slippage.",
        "The stop equals the slippage allowance.",
        "All three levels exceed the allowance.",
    ),
    "guard.portfolio_risk.partial_exit_below_one_1_000_unit_step": (
        "The planned reduction disappears when rounded to whole steps.",
        "Require at least one whole 1,000-unit reduction step.",
        "Half of 1,000 units is below one step.",
        "Half of 2,000 units gives one step.",
    ),
    "guard.portfolio_risk.risk_or_free_margin_below_one_1_000_unit_step": (
        "The account cannot support the minimum opening quantity.",
        "Check that risk and free margin both cover one step.",
        "The available budget supports only 800 units.",
        "Both constraints cover 1,000 units.",
    ),
    "guard.portfolio_risk.spread_cap_exceeded": (
        "The current bid–ask distance exceeds the allowed point count.",
        "Compare current spread with the configured point limit.",
        "Spread 4 exceeds a cap of 3.",
        "Spread 3 meets the cap.",
    ),
    "guard.portfolio_risk.stop_inside_effective_spread": (
        "Spread and slippage consume the full protective distance.",
        "Require stop distance greater than spread plus slippage.",
        "Spread 2 and slippage 1 consume a three-point stop.",
        "A four-point stop leaves one point.",
    ),

    # research_backend/app/smt_history.py
    "alert.smt_confirmed": (
        "A qualifying divergence confirmation was recorded.",
        "Check pair evidence and confirmation strictly after the alert cutoff.",
        "A valid confirmation arrives at 10:01 after a 10:00 cutoff.",
        "A confirmation at 10:00 is too early.",
    ),

    # research_backend/app/strategy_definitions.py
    "outcome.strategy_definitions.ambiguous_binding_branch": (
        "The binding is optional.",
        "Bind evidence only on a required branch.",
        "One arm of an OR names a gap that the other can skip.",
        "Both conditions are mandatory.",
    ),
    "outcome.strategy_definitions.crt_invalidation_requires_reference": (
        "Invalidation observes another range.",
        "Track the selected CRT reference and producer throughout invalidation.",
        "Range A starts the attempt but range B cancels it.",
        "Cancellation explicitly checks range A.",
    ),
    "outcome.strategy_definitions.crt_lifecycle_requires_reference": (
        "A later CRT state lost its reference.",
        "Bind each lifecycle test to the original range alias.",
        "The sweep follows whichever range is newest.",
        "The sweep follows the pinned range.",
    ),
    "outcome.strategy_definitions.crt_reclaim_requires_reference": (
        "The reclaim lacks a matching range.",
        "Use the selected CRT alias from the same dependency.",
        "A reclaim refers to a different detector.",
        "The reclaim names the original detector and range.",
    ),
    "outcome.strategy_definitions.cyclic_producers": (
        "Indicator inputs depend on themselves.",
        "Follow producer edges until each reaches independent inputs.",
        "Detector A needs B and B needs A.",
        "B uses raw bars and A uses B.",
    ),
    "outcome.strategy_definitions.cyclic_rule_graph": (
        "Rule ordering is impossible.",
        "Combine temporal and alias precedence into an acyclic graph.",
        "A must precede B and B must precede A.",
        "Only A precedes B.",
    ),
    "outcome.strategy_definitions.duplicate_alias": (
        "An evidence name has two owners.",
        "Assign a distinct alias to every binding.",
        "Two rules both publish gapA.",
        "They publish gapA and gapB.",
    ),
    "outcome.strategy_definitions.duplicate_id": (
        "A rule identifier collides.",
        "Keep group and condition IDs distinct.",
        "A group and leaf both use entry1.",
        "The group uses group1.",
    ),
    "outcome.strategy_definitions.incompatible_family_alias": (
        "The alias cannot select this family.",
        "Require an earlier mandatory binding with the same dependency and family category.",
        "A gap event tries to reuse a swing alias.",
        "A gap update uses its own earlier gap alias.",
    ),
    "outcome.strategy_definitions.incompatible_pair": (
        "The comparison pair is inconsistent.",
        "Use two distinct approved instruments on matching sources and price bases.",
        "Both roles use EURUSD.",
        "EURUSD and GBPUSD share one bid feed.",
    ),
    "outcome.strategy_definitions.incompatible_price_basis": (
        "Execution and instrument prices disagree.",
        "Match the execution basis to the traded binding.",
        "The instrument uses bid bars and execution specifies ask bars.",
        "Both specify bid bars.",
    ),
    "outcome.strategy_definitions.invalid_crt_activation": (
        "The attempt lacks a valid CRT anchor.",
        "Select a required independent historical CRT reference in context.",
        "The anchor first appears during trigger.",
        "Context already binds the active historical reference.",
    ),
    "outcome.strategy_definitions.invalid_expected_value": (
        "The comparison value has the wrong domain.",
        "Check the allowed choices or positive finite price requirement.",
        "A price predicate expects zero.",
        "It expects 1.125.",
    ),
    "outcome.strategy_definitions.invalid_exposure": (
        "A risk limit has no unique role.",
        "Set at most one limit for each declared instrument.",
        "Two risk caps target PRIMARY.",
        "One limit targets PRIMARY.",
    ),
    "outcome.strategy_definitions.invalid_family_selection": (
        "A family selector and its alias disagree.",
        "Pair BOUND_FAMILY with a family alias.",
        "Bound mode leaves the alias empty.",
        "It names the earlier gap binding.",
    ),
    "outcome.strategy_definitions.invalid_indicator_binding": (
        "A detector uses the wrong instrument role.",
        "Assign SMT to a declared pair and other producers to one declared role.",
        "SMT reads PRIMARY alone.",
        "SMT reads PAIR with a declared peer.",
    ),
    "outcome.strategy_definitions.invalid_indicator_parameter": (
        "A detector setting fails field validation.",
        "Check the reported settings field against its declared type and bounds.",
        "A numeric period contains the word fast.",
        "A permitted integer replaces it.",
    ),
    "outcome.strategy_definitions.invalid_negation": (
        "Negation cannot resolve its child.",
        "Use exactly one child and propagate unknown evidence.",
        "NOT has two children.",
        "NOT wraps one condition and preserves unknown.",
    ),
    "outcome.strategy_definitions.invalid_producer_binding": (
        "An upstream detector is incompatible.",
        "Match the exact ordered producer list, role and frame.",
        "An M5 detector consumes an M15 predecessor where M5 is required.",
        "Both use M5 on the same role.",
    ),
    "outcome.strategy_definitions.invalid_scope": (
        "The strategy lacks a usable scope.",
        "Supply a nonblank name and a known calendar.",
        "The calendar is unknown.",
        "A named study has a declared session calendar.",
    ),
    "outcome.strategy_definitions.invalid_sequence": (
        "A sequence has no usable event chain.",
        "Require at least two ordered event conditions.",
        "The sequence contains only a sweep.",
        "A sweep precedes a reclaim.",
    ),
    "outcome.strategy_definitions.invalid_sequence_bound": (
        "A sequence limit has no valid clock.",
        "Apply a window to a sequence using a declared frame.",
        "An M5-only strategy counts M15 bars.",
        "It counts M5 bars.",
    ),
    "outcome.strategy_definitions.invalid_temporal_link": (
        "Two events lack a valid time relation.",
        "Check distinct endpoints, unique links and required time bounds.",
        "Event A is required before itself.",
        "A precedes distinct event B once.",
    ),
    "outcome.strategy_definitions.invalid_unknown_policy": (
        "An unknown-state setting is misplaced.",
        "Only NOT declares how to propagate unknown values.",
        "An AND group declares its own unknown policy.",
        "The AND group omits that setting.",
    ),
    "outcome.strategy_definitions.management_after_target": (
        "A management step activates too late.",
        "Place activation strictly below the target multiple.",
        "Breakeven and target both start at 2R.",
        "Breakeven starts at 1R before a 2R target.",
    ),
    "outcome.strategy_definitions.missing_dependency": (
        "A rule cites no declared detector.",
        "Resolve each dependency ID in the strategy.",
        "A rule names gap2 but only gap1 exists.",
        "A matching gap2 is declared.",
    ),
    "outcome.strategy_definitions.partial_reward_below_minimum": (
        "Scaling out lowers gross reward too far.",
        "Weight each planned exit by its fraction before checking minimum R.",
        "Half at 1R and half at 2R average 1.5R against a 2R floor.",
        "Half at 1R and half at 3R average 2R.",
    ),
    "outcome.strategy_definitions.purpose_mismatch": (
        "Evidence belongs to another use.",
        "Match the required observation purpose.",
        "A recorded exercise requests evidence marked for a different purpose.",
        "The purpose matches the exercise.",
    ),
    "outcome.strategy_definitions.recorded_scope": (
        "The recorded replay has incompatible inputs.",
        "Use saved MT5 evidence with zero modeled delay.",
        "A recorded binding adds five seconds of modeled delay.",
        "Saved MT5 evidence uses zero added delay.",
    ),
    "outcome.strategy_definitions.risk_cap_below_intent": (
        "The trade intent exceeds a cap.",
        "Compare intended per-trade risk with each applicable ceiling.",
        "Risk 12 exceeds the cap of 10.",
        "Risk 10 meets that ceiling.",
    ),
    "outcome.strategy_definitions.rule_complexity": (
        "The condition graph exceeds its budget.",
        "Stay within 96 nodes and depth 6.",
        "A seventh nested level is requested.",
        "A shallow eight-node graph fits.",
    ),
    "outcome.strategy_definitions.smt_role_requires_divergence": (
        "Pair roles lack a confirmed divergence.",
        "Bind the role to prior SMT_CONFIRMED evidence from the same dependency.",
        "A leader test cites an unrelated swing.",
        "It cites the confirmed pair divergence.",
    ),
    "outcome.strategy_definitions.target_below_minimum": (
        "The target multiple is too small.",
        "Compare fixed target R against the minimum reward-to-risk setting.",
        "Target 1.5R falls below a 2R minimum.",
        "Target 2R meets that minimum.",
    ),
    "outcome.strategy_definitions.unbound_expiry_timeframe": (
        "Expiry uses an undeclared clock.",
        "Declare the frame used to count expiry bars.",
        "Expiry counts H1 but only M5 is declared.",
        "Expiry counts declared M5 bars.",
    ),
    "outcome.strategy_definitions.unbound_traded_role": (
        "The proposed instrument is absent.",
        "Map the trade role to a declared instrument.",
        "The intent trades COMPARISON without a peer.",
        "The intent trades the declared primary.",
    ),
    "outcome.strategy_definitions.unresolved_required": (
        "A required setting remains undecided.",
        "Resolve the reported field before marking the definition ready.",
        "A required risk field is still blank.",
        "The field has a valid explicit value.",
    ),
    "outcome.strategy_definitions.unsupported_algorithm": (
        "The detector version is unavailable.",
        "Compare its version with the supported algorithm revision.",
        "A removed detector revision is requested.",
        "The pinned version matches the catalog.",
    ),
    "outcome.strategy_definitions.unsupported_basis": (
        "The source cannot supply this price basis.",
        "Use bid or ask for saved Dukascopy quotes.",
        "The binding requests last trade.",
        "The binding requests bid.",
    ),
    "outcome.strategy_definitions.unsupported_evidence_state": (
        "This observation cannot use that evidence state.",
        "Match the state listed for the observation.",
        "A historical-only observation requests current state.",
        "It requests historical evidence.",
    ),
    "outcome.strategy_definitions.unsupported_indicator_parameter": (
        "A setting combination is unsupported.",
        "Check the detector’s cross-field restrictions after validating individual fields.",
        "Two individually valid settings cannot be combined.",
        "The same settings pass the detector together.",
    ),
    "outcome.strategy_definitions.unsupported_observation": (
        "The field belongs to another detector.",
        "Use an observation defined for this dependency.",
        "A CRT rule requests an SMT confirmation.",
        "A CRT rule requests its reference.",
    ),
    "outcome.strategy_definitions.unsupported_operator": (
        "The comparison is unavailable for this field.",
        "Choose an operator supported by the observation.",
        "A categorical field is tested as a numeric range.",
        "A listed equality check uses an allowed category.",
    ),
    "outcome.strategy_definitions.unsupported_phase_order": (
        "A later phase is required too early.",
        "Follow supported phase precedence.",
        "The trigger must precede its own context.",
        "Context precedes the trigger.",
    ),
    "outcome.strategy_definitions.unsupported_schema_version": (
        "The definition has an invalid schema marker.",
        "Use an integer schema revision accepted by the parser.",
        "The version is the text two.",
        "It is integer 2.",
    ),
    "outcome.strategy_definitions.unsupported_timeframe": (
        "A detector frame is unavailable.",
        "Declare the frame and use M5 for CRT.",
        "CRT selects M15.",
        "CRT selects declared M5.",
    ),
    "outcome.strategy_definitions.untracked_latched_crt_reference": (
        "A latched context contains an extra range.",
        "Track only the selected CRT reference when latching context.",
        "The context remembers two separate CRT reference conditions.",
        "Only the chosen reference is latched.",
    ),

    # research_backend/app/strategy_evaluation_routes.py
    "outcome.strategy_evaluation_routes.evaluation_unavailable": (
        "The evaluator rejected its inputs.",
        "Read the reported input error before interpreting a decision.",
        "The requested observation scope is invalid.",
        "A valid scope reaches evaluation.",
    ),
    "outcome.strategy_evaluation_routes.exact_cutoff_reconstruction_required": (
        "The exact prior cut cannot be reconstructed.",
        "Require the original inputs at the original cutoff.",
        "Only a later snapshot survives.",
        "The original timed inputs remain available.",
    ),
    "outcome.strategy_evaluation_routes.legacy_evaluation_read_only": (
        "The saved result uses an older evaluator.",
        "Preserve earlier decisions when recalculating with the current version.",
        "A v5 decision is submitted for current replay.",
        "A fresh v6 evaluation can be compared separately.",
    ),
    "outcome.strategy_evaluation_routes.resource_limit": (
        "The requested calculation exceeded its budget.",
        "Check the declared evaluation resource limits.",
        "A request exceeds the supported work limit.",
        "A bounded study completes within the limit.",
    ),

    # research_backend/app/strategy_evaluator.py
    "outcome.strategy_evaluator.bound_current_predicate_false": (
        "The selected condition has turned false.",
        "Evaluate the bound current value again.",
        "An active gap is now filled.",
        "The same gap remains active.",
    ),
    "outcome.strategy_evaluator.bound_evidence_stale": (
        "The selected evidence is too old.",
        "Compare its availability with the maximum age.",
        "A six-minute-old state has a five-minute limit.",
        "A four-minute-old state fits.",
    ),
    "outcome.strategy_evaluator.bound_family_terminal": (
        "The chosen family has ended.",
        "Check for a terminal revision before reusing it.",
        "The bound setup expired on the previous bar.",
        "Its latest revision remains active.",
    ),
    "outcome.strategy_evaluator.bound_family_unavailable": (
        "The family has no established parent.",
        "Require a successful parent binding first.",
        "The alias points to an unknown result.",
        "The parent selected an eligible event.",
    ),
    "outcome.strategy_evaluator.bound_reference_terminal": (
        "The tracked reference expired or was invalidated.",
        "Follow the original CRT range to its latest state.",
        "The pinned range is marked expired.",
        "A different range expires.",
    ),
    "outcome.strategy_evaluator.bound_reference_uncertain": (
        "The tracked reference cannot be verified.",
        "Require a known state for the selected CRT family.",
        "Coverage stops before the latest range update.",
        "A continuous history confirms the active range.",
    ),
    "outcome.strategy_evaluator.candidate_limit_exceeded": (
        "Too many events qualify for selection.",
        "Compare eligible candidates with the attempt limit.",
        "Four matches exceed a cap of three.",
        "Three matches fit that cap.",
    ),
    "outcome.strategy_evaluator.canonical_evidence": (
        "A rule has qualifying evidence.",
        "Check the selected event and its availability.",
        "The recorded gap satisfies the requested field by 10:02.",
        "The gap only becomes available at 10:03.",
    ),
    "outcome.strategy_evaluator.canonical_trigger_qualified": (
        "The trigger qualifies.",
        "Trace context, setup and the subsequent trigger.",
        "A 10:01 setup receives valid confirmation at 10:02.",
        "The trigger has yet to confirm.",
    ),
    "outcome.strategy_evaluator.causal_window_not_met": (
        "The match falls outside the allowed window.",
        "Measure from the required predecessor.",
        "An event arrives four bars into a three-bar window.",
        "It arrives on bar two.",
    ),
    "outcome.strategy_evaluator.causal_window_satisfied": (
        "The events meet the time constraint.",
        "Check both order and distance.",
        "The confirmation follows the setup by two bars within a three-bar cap.",
        "It arrives after four bars.",
    ),
    "outcome.strategy_evaluator.context_activated": (
        "The strategy can look for a setup.",
        "Confirm context and any required reference.",
        "A valid context selects its range.",
        "The context is still missing a reference.",
    ),
    "outcome.strategy_evaluator.context_or_reference_unavailable": (
        "The attempt cannot enter setup search.",
        "Check context truth and reference selection separately.",
        "Context passes but the required range is absent.",
        "Both context and range qualify.",
    ),
    "outcome.strategy_evaluator.context_pending": (
        "The attempt starts waiting for context.",
        "Look for a later context transition.",
        "The attempt has just been initialized.",
        "Context has already activated.",
    ),
    "outcome.strategy_evaluator.continuous_context_failed": (
        "Required context ceased to hold.",
        "Recheck continuous context at each cut.",
        "The trend condition turns false before trigger.",
        "The trend remains true.",
    ),
    "outcome.strategy_evaluator.crt_revision_uncertain": (
        "A CRT revision has unresolved validity.",
        "Verify the range revision before selecting evidence.",
        "The revision history has an unresolved gap.",
        "The active revision is fully established.",
    ),
    "outcome.strategy_evaluator.current_match_precedes_phase": (
        "The current match predates the phase.",
        "Compare its availability to phase start.",
        "The relevant observation arrived at 09:59 for a phase starting at 10:00.",
        "It arrived at 10:01.",
    ),
    "outcome.strategy_evaluator.evidence_window_stale": (
        "Older history falls outside the freshness window.",
        "Check which prior observations were excluded by age.",
        "The only match is seven minutes old under a five-minute limit.",
        "A matching update is two minutes old.",
    ),
    "outcome.strategy_evaluator.exact_evidence_ineligible": (
        "The specific reference fails eligibility.",
        "Check the exact event and purpose.",
        "A selected reference lacks required provenance.",
        "That exact reference has admissible evidence.",
    ),
    "outcome.strategy_evaluator.expiry_coverage_unknown": (
        "The elapsed setup window is uncertain.",
        "Count only verifiable progress on the expiry clock.",
        "A bar needed to count expiry is missing.",
        "Every required expiry bar is available.",
    ),
    "outcome.strategy_evaluator.explicit_invalidation": (
        "An invalidation rule fired.",
        "Check its positive evidence before considering a trigger.",
        "The price breaches the defined invalidation level.",
        "Price stays inside the limit.",
    ),
    "outcome.strategy_evaluator.invalid_field_projection": (
        "A field cannot be compared reliably.",
        "Check the evidence field and its expected type.",
        "A price field is absent from a projected event.",
        "The field contains a usable price.",
    ),
    "outcome.strategy_evaluator.invalidation_unknown": (
        "The cancellation condition cannot be resolved.",
        "Preserve unknown evidence as unknown.",
        "A missing observation prevents testing the stop condition.",
        "Complete observations show no breach.",
    ),
    "outcome.strategy_evaluator.latched_phase_no_longer_satisfied": (
        "A retained phase no longer qualifies.",
        "Recheck the current predicates retained from activation.",
        "One required current predicate drops out.",
        "All retained conditions still hold.",
    ),
    "outcome.strategy_evaluator.maintained_current_predicate_satisfied": (
        "The bound condition still holds.",
        "Verify the same event under current evidence.",
        "The original gap remains open on the next cut.",
        "Only a replacement gap is open.",
    ),
    "outcome.strategy_evaluator.maintained_temporal_window_not_proven": (
        "The retained time condition lacks proof.",
        "Verify the relation again at the current cut.",
        "The retained event falls beyond its allowed window.",
        "The time relation is still proven.",
    ),
    "outcome.strategy_evaluator.no_match_complete_coverage": (
        "A full search found no match.",
        "Confirm complete coverage before concluding false.",
        "All five bars exist and none meets the condition.",
        "One missing bar leaves the outcome uncertain.",
    ),
    "outcome.strategy_evaluator.producer_coverage_gap": (
        "A detector has a coverage gap.",
        "Check the producer record in the requested interval.",
        "An M5 detector missed the 10:05 update.",
        "All expected detector outputs are present.",
    ),
    "outcome.strategy_evaluator.required_source_coverage_unknown": (
        "Required source coverage is unknown.",
        "Verify coverage before relying on current states.",
        "A required input stops before the cut.",
        "Each required source reaches the cut.",
    ),
    "outcome.strategy_evaluator.setup_activated": (
        "A setup has been established.",
        "Record the setup time before seeking later confirmation.",
        "A qualifying sweep appears after context.",
        "Context alone has appeared.",
    ),
    "outcome.strategy_evaluator.setup_expiry_during_uncertainty": (
        "The setup timed out during uncertainty.",
        "Keep the expiry clock moving while evidence is unresolved.",
        "The deadline passes during an uncertain phase.",
        "Fresh evidence arrives before the deadline.",
    ),
    "outcome.strategy_evaluator.setup_expiry_reached": (
        "The setup lifetime has elapsed.",
        "Compare the observed duration with its expiry.",
        "A three-bar lifetime is exhausted.",
        "Only two bars have elapsed.",
    ),
    "outcome.strategy_evaluator.setup_not_established": (
        "The setup is still unproven.",
        "Check the setup result and remaining evaluation time.",
        "Context holds but the required sweep is absent.",
        "The required sweep qualifies.",
    ),
    "outcome.strategy_evaluator.smt_absence_not_established": (
        "Missing divergence evidence cannot prove absence.",
        "Check both instruments and the divergence lifecycle.",
        "No confirming pair record is available.",
        "A recorded confirmation establishes its presence.",
    ),
    "outcome.strategy_evaluator.temporal_predecessor_false": (
        "An earlier required condition failed.",
        "Test the preceding event before the next one.",
        "A required sweep is definitively false.",
        "A confirmed sweep satisfies the prerequisite.",
    ),
    "outcome.strategy_evaluator.temporal_predecessor_unknown": (
        "An earlier condition is unresolved.",
        "Resolve uncertainty before testing the later event.",
        "Missing bars obscure the first condition.",
        "Complete data settles the first condition.",
    ),
    "outcome.strategy_evaluator.temporal_window_unresolved": (
        "The event spacing cannot be established.",
        "Verify both timestamps and any required bar count.",
        "A missing interval prevents counting bars.",
        "Every intervening bar is accounted for.",
    ),
    "outcome.strategy_evaluator.trigger_not_established": (
        "Confirmation is still absent.",
        "Look for a qualifying trigger before evaluation ends.",
        "The setup exists without confirmation.",
        "A later eligible trigger appears.",
    ),
    "outcome.strategy_evaluator.trigger_requires_later_evidence": (
        "Confirmation must follow setup.",
        "Require a later decision cutoff.",
        "Both outcomes first appear at 10:05.",
        "The trigger appears at 10:06 after the 10:05 setup.",
    ),

    # research_backend/app/strategy_evidence.py
    "outcome.strategy_evidence.calculation_scope_mismatch": (
        "The evidence belongs to another calculation.",
        "Use the same producer instance for this snapshot.",
        "A record comes from a second calculation.",
        "The record belongs to the pinned snapshot.",
    ),
    "outcome.strategy_evidence.canonical_active_revision": (
        "A confirmed revision remains active.",
        "Find the latest eligible revision at the cut.",
        "Revision 2 is active when evaluated.",
        "Revision 3 already ended that family.",
    ),
    "outcome.strategy_evidence.current_revision_ineligible": (
        "The current revision fails eligibility.",
        "Inspect the latest revision’s acceptance state.",
        "A superseding record is ineligible.",
        "The latest revision passes the evidence checks.",
    ),
    "outcome.strategy_evidence.dependency_unavailable": (
        "A declared upstream source is unavailable.",
        "Confirm dependency compatibility.",
        "The required producer cannot be resolved.",
        "The saved dependency has the right source.",
    ),
    "outcome.strategy_evidence.exact_reference_unavailable": (
        "The requested event cannot be found.",
        "Resolve its exact identifier.",
        "The event ID is missing from the snapshot.",
        "Its exact record exists.",
    ),
    "outcome.strategy_evidence.family_not_observed": (
        "The family has no observed revision yet.",
        "Search only through the current cutoff.",
        "The first event arrives after the cut.",
        "A family revision is already present.",
    ),
    "outcome.strategy_evidence.invalid_temporal_evidence": (
        "The event timing is inconsistent.",
        "Check temporal validity before admitting evidence.",
        "An event claims availability before it can be known.",
        "Its availability follows observation.",
    ),
    "outcome.strategy_evidence.outside_evaluated_snapshot": (
        "The requested time exceeds the evaluated range.",
        "Keep queries within the pinned cutoff.",
        "A 10:01 query uses a snapshot ending at 10:00.",
        "A 09:59 query is within range.",
    ),
    "outcome.strategy_evidence.producer_coverage_gap": (
        "A gap interrupts the active-state history.",
        "Look for missing coverage after the last revision.",
        "A 10:02 gap follows a 10:01 update.",
        "A newer complete revision resolves the gap.",
    ),
    "outcome.strategy_evidence.purpose_mismatch": (
        "The evidence use differs from the request.",
        "Compare the recorded and requested purposes.",
        "Simulation evidence is requested for a different purpose.",
        "Both purposes match.",
    ),
    "outcome.strategy_evidence.reference_not_yet_available": (
        "The exact event is known too late.",
        "Check availability rather than chart placement.",
        "A 10:00 event arrives at 10:02 for a 10:01 cut.",
        "The same record is available by 10:01.",
    ),
    "outcome.strategy_evidence.research_only": (
        "The evidence is limited to research.",
        "Read the declared eligibility before interpreting results.",
        "A research record illustrates a pattern.",
        "A separate eligible simulation record has its own status.",
    ),
    "outcome.strategy_evidence.smt_lifecycle_unresolved": (
        "The divergence state is unresolved.",
        "Require the appropriate confirmed SMT state.",
        "The latest pair event lacks confirmation.",
        "The latest pair event is confirmed.",
    ),

    # research_backend/app/strategy_midnight.py
    "outcome.strategy_midnight.invalid_midnight_capability": (
        "The frozen Midnight definition was changed incompatibly.",
        "Match its M3 trigger, M15 context, H1 bias and pinned inputs.",
        "The trigger is changed to M5.",
        "The trigger remains M3.",
    ),

    # research_backend/app/strategy_routes.py
    "outcome.strategy_routes.history_limit": (
        "The version history is full.",
        "The current limit is 200 versions.",
        "Saving after version 200 is blocked.",
        "Version 199 has one slot left.",
    ),
    "outcome.strategy_routes.invalid_json": (
        "The body cannot be parsed safely.",
        "Require bounded JSON with distinct keys.",
        "Two fields both claim the name key.",
        "One name appears once.",
    ),
    "outcome.strategy_routes.invalid_mutation": (
        "The requested edit is malformed.",
        "Check all required fields and the integer expected version.",
        "A revision omits its expected version.",
        "The current version is supplied as an integer.",
    ),
    "outcome.strategy_routes.invalid_number": (
        "A numeric value is not finite.",
        "Check for overflow after decoding.",
        "An exponent of 9999 overflows a floating value.",
        "A value of 1.25 remains finite.",
    ),
    "outcome.strategy_routes.invalid_object": (
        "The top-level payload has the wrong shape.",
        "Send one object.",
        "The root is an array.",
        "The root has named fields.",
    ),
    "outcome.strategy_routes.legacy_requires_revision": (
        "The old definition needs migration.",
        "Create a supported revision before further evaluation.",
        "An old definition is submitted unchanged.",
        "A validated revision uses the supported schema.",
    ),
    "outcome.strategy_routes.payload_complexity": (
        "The request exceeds parsing limits.",
        "Stay within 4,096 items and depth 32.",
        "An object nests 33 levels deep.",
        "Two nested fields fit.",
    ),
    "outcome.strategy_routes.schema_downgrade": (
        "The saved schema would go backwards.",
        "Preserve or increase the schema version.",
        "Version 3 is replaced with schema 2.",
        "A revision keeps schema 3.",
    ),
    "outcome.strategy_routes.strategy_archived": (
        "The strategy is archived.",
        "Check the current archive state before editing.",
        "An edit targets an archived strategy.",
        "An active version passes this check.",
    ),
    "outcome.strategy_routes.version_conflict": (
        "Another change was saved first.",
        "Compare expected and stored versions.",
        "A tab still expects 4 after version 5 was saved.",
        "A refreshed tab expects 5.",
    ),
}


def evidence(row):
    """Look up the exact inventory identifier. Never echo caller labels or settings."""
    try:
        meaning, rule, example, near = _CASES[row["id"]]
    except (KeyError, TypeError):
        raise ValueError("Missing reason lesson") from None
    return dict(meaning=meaning, rule=rule, example=example, near_miss=near)
