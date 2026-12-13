"""Editable research example using the existing Strategy Builder contract."""

from .strategy_routes import rule


def starter():
    def group(name, state, bind=True):
        condition = rule(name + "_gap", "gap", "FVG_STATE", state)
        condition.update(
            selection="BOUND_FAMILY" if bind else "EARLIEST_ELIGIBLE",
            same_family_as="formation" if bind else None,
            alias=None if bind else "formation",
        )
        return {"type": "GROUP", "id": name, "operator": "ALL", "children": [condition]}

    expiry = {"unit": "SECONDS", "count": 900}
    return {
        "schema_version": 2,
        "defaults_policy": "STRATEGY_DEFAULTS_V2",
        "status": "READY_FOR_EVALUATION",
        "name": "EURUSD · M1 gap retest study",
        "description": "Research example. Study a fixed long intent on the first partial close mitigation of either gap direction.",
        "availability_modes": ["HISTORICAL_SIMULATION"],
        "instruments": {
            "primary": {
                "symbol": "EURUSD",
                "source": "MT5_SAVED",
                "price_basis": "BID",
                "modeled_delay_seconds": 0,
            },
            "calendar": {"kind": "forex_weekly"},
        },
        "timeframes": {"context": "M1", "trigger": "M1"},
        "indicators": [
            {
                "id": "gap",
                "indicator": "FVG",
                "algorithm_version": 1,
                "role": "PRIMARY",
                "timeframe": "M1",
                "settings": {"mitigation": "close"},
            }
        ],
        "context": group("context", "ACTIVE", False),
        "setup": group("setup", "ACTIVE"),
        "trigger": group("trigger", "PARTIALLY_MITIGATED"),
        "invalidation": group("invalidation", "FULLY_MITIGATED"),
        "expiry": expiry,
        "attempt": {"context_mode": "LATCHED", "candidate_limit": 32, "expiry_origin": "CONTEXT_ACTIVATION"},
        "trade_intent": {
            "role": "PRIMARY",
            "direction": "LONG",
            "entry": {"kind": "MARKET"},
            "earliest": "AFTER_CAUSAL_AVAILABILITY",
            "expiry": expiry,
        },
        "execution": {
            "price_basis": "BID",
            "spread_bps": 0,
            "slippage_bps": 0,
            "commission_bps": 0,
            "intrabar": "REJECT_AMBIGUOUS",
        },
        "risk": {
            "account_risk_pct": 0.5,
            "max_simultaneous_exposure_pct": 1,
            "max_session_loss_pct": 2,
            "min_reward_risk": 2,
            "instrument_limits": [{"role": "PRIMARY", "max_risk_percent": 0.5}],
        },
        "management": {
            "initial_stop": {"kind": "FIXED_PIPS", "distance": 10},
            "target": {"kind": "REWARD_MULTIPLE", "multiple": 2},
        },
    }
