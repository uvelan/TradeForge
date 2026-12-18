"""Teaching inventory additions for concepts that have no standalone registry symbol."""

TOPICS = {
    "market": {
        "isin": "ISIN", "lot": "Lot", "currency": "Base and quote currency", "pip": "Pip",
        "ticks": "Tick size and price scale", "share": "Share", "clock": "Sessions and holidays",
    },
    "data": {
        "bid": "Bid", "ask": "Ask", "spread": "Spread", "last": "Last traded price",
        "ohlc": "OHLC", "volume": "Volume", "aggregation": "Bar aggregation and closure",
        "latency": "Receipt latency", "fallback": "Provider fallback", "adjustment": "Price adjustment",
    },
    "strategy": {
        "crt_phase1": "CRT level retest", "crt_phase2": "CRT zone entries", "crt_phase3": "CRT confluence",
        "crt_combined": "Combined session studies", "crt_forward": "EURUSD post-close forward study",
        "swing": "Overnight gap and carry", "mss": "Market structure shift", "smt": "SMT divergence",
    },
    "invest": {
        "statement": "Statement and filing date", "earnings": "Earnings per share", "pe": "Price to earnings",
        "roce": "Return on capital employed", "roe": "Return on equity", "debt": "Net debt",
        "cash_flow": "Free cash flow", "sector": "Sector comparison", "split": "Stock split",
        "dividend": "Dividend", "action": "Corporate action", "weight": "Portfolio weight",
        "rebalance": "Rebalancing", "benchmark": "Benchmark",
    },
    "trade": {
        "slippage": "Slippage", "fees": "Fees", "sizing": "Sizing", "win_lock": "Daily win target",
        "partial": "Partial exit", "rr": "Effective reward per unit of risk", "correlation": "Correlation",
    },
    "metric": {
        "net": "Realized and unrealized profit", "r": "R multiple", "hit_rate": "Hit rate",
        "expectancy": "Expectancy", "profit_factor": "Profit factor", "drawdown": "Drawdown",
        "walk_forward": "Walk-forward testing", "bootstrap": "Bootstrap", "sample": "Sample size",
        "look_ahead": "Look-ahead bias",
    },
    "agent": {
        "feature": "Feature", "regime": "Market regime", "rank": "Candidate ranking",
        "uncertainty": "Uncertainty", "abstain": "Abstention", "shadow": "Shadow trade",
        "missed": "Missed winner", "avoided": "Avoided loss", "drift": "Drift",
        "promotion": "Promotion", "rollback": "Rollback",
    },
    "operations": {
        "login": "Login and permissions", "recording": "Recording", "health": "Feed health",
        "retry": "Retry", "schedule": "Schedules", "emergency": "Emergency stop",
        "recovery": "Recovery", "backup": "Backup", "restore": "Restore",
    },
}

GLOSSARY = {
    "indicator.fair_value_gap": dict(aliases=["FVG"], meaning="A gap between the first and third candles of a three-bar sequence."),
    "cash.signal.vwap": dict(aliases=["VWAP"], meaning="A volume-weighted average price over the configured window."),
    "data.ohlc": dict(aliases=["OHLC"], meaning="Opening, highest, lowest and closing price of a bar."),
    "trade.rr": dict(aliases=["R:R"], meaning="Potential net reward divided by potential net loss."),
    "invest.pe": dict(aliases=["P/E"], meaning="Price per share divided by comparable earnings per share."),
    "invest.split": dict(aliases=["Stock split"], meaning="A change in share count and per-share units."),
    "agent.abstain": dict(aliases=["Wait"], meaning="Withhold a trade when no candidate passes every required check."),
}

# Source-controlled specification inputs, never actual signals or live market evidence.
EXAMPLES = {
    "A": dict(
        title="A bullish gap can still fail the reward check",
        methods=["indicator.fair_value_gap", "trade.rr"],
        question="Which completed bar establishes the gap?",
        ohlc_points=[[109940, 110000, 109920, 109980], [109980, 110150, 109970, 110130],
                     [110130, 110180, 110060, 110100]],
        points_per_pip=10, entry_ask=110040, stop_bid=109940, targets_bid=[110260, 110280],
        extra_cost_points=10, minimum_multiple=2, expected_eligible=[False, True],
        counterexample="Equal first high and third low remove the strict gap.",
    ),
    "B": dict(
        title="VWAP reclaim and a single completed trade",
        methods=["cash.signal.vwap", "trade.partial"],
        question="Which close crosses the five-bar VWAP, and when does the position return to zero?",
        # Relative M1 opening time in ms, OHLC in paise, volume in shares.
        bars=[[0, 10000, 10020, 9980, 10000, 100],
              [60000, 10000, 10400, 10000, 10200, 200],
              [120000, 10200, 10200, 10000, 10100, 100],
              [180000, 10100, 10300, 10100, 10200, 50],
              [240000, 10200, 10200, 10000, 10100, 150],
              [300000, 10100, 10200, 10100, 10150, 150]],
        window=5, volume_pct=100, expected_vwap_paise=10125,
        no_cross_previous=[240000, 10150, 10160, 10000, 10140, 150],
        entry_paise=10160, exits=[[5, 10260], [5, 10380]], cost_paise_per_share=5, expected_net_paise=1550,
        counterexample="Both closes above the reference VWAP mean no fresh bullish reclaim.",
    ),
    "C": dict(
        title="A split changes units",
        methods=["invest.pe", "invest.split"],
        question="Has valuation changed after a two-for-one split?",
        shares=10, price_paise=40000, earnings_paise=2000, split_factor=2, expected_multiple=20,
        counterexample="Do not combine a split-adjusted price with unadjusted earnings.",
    ),
    "D": dict(
        title="A later rally cannot override a decision",
        methods=["agent.abstain", "agent.missed", "agent.avoided"],
        question="Which candidate is eligible at the decision cutoff?",
        blockers=["reward_below_minimum", "missing_confirmation", "portfolio_limit"],
        expected_action="abstain", reveal_after_commit=["missed winner", "avoided loss"],
        counterexample="If no later executable entry exists, the hypothetical outcome remains unknown.",
    ),
}
