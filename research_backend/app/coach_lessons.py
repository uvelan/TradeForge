"""Versioned synthetic practice cards. Keep v1 immutable when adding new material."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    evidence: str
    choices: tuple[str, str]
    answer: int
    feedback: str


@dataclass(frozen=True)
class Skill:
    title: str
    objective: str
    cases: tuple[Case, Case]


COURSE = {
    "context": Skill(
        "Context · market sessions",
        "Identify the applicable session using the given clock and calendar.",
        (
            Case(
                "The practice window is 08:00–10:00 London, end exclusive. Today London is UTC+1. It is 09:00 UTC.",
                ("Inside the window", "Window has ended"),
                1,
                "09:00 UTC maps to 10:00 local. A half-open window excludes its right boundary.",
            ),
            Case(
                "The window starts at 08:00 London. On this date London is UTC+0. The simulated clock reads 08:00 UTC.",
                ("Window has opened", "Wait one hour"),
                0,
                "The opening instant is included. Take the offset from the session date, never a fixed summer offset.",
            ),
        ),
    ),
    "observation": Skill(
        "Observation · data quality",
        "Distinguish an observed price from a usable quote.",
        (
            Case(
                "The snapshot says 10:00:00 UTC. The only GBPUSD quote carries 10:00:02 UTC. The allowed age is 5 seconds.",
                ("Quarantine the quote", "Use it because it is close"),
                0,
                "Negative age signals a clock mismatch or future data. The age must be between zero and the maximum.",
            ),
            Case(
                "A 10:00 M5 bar closes at 10:05 and reaches the recorder at 10:05:03. You are replaying 10:05:01.",
                ("Use the final high", "Keep the close hidden"),
                1,
                "A closed bar is still unavailable before its receipt. At 10:05:03 this fixture permits its use.",
            ),
        ),
    ),
    "evidence": Skill(
        "Evidence · structure and liquidity",
        "Separate a wick through a level from a confirmed close.",
        (
            Case(
                "The drill requires an M5 close above 1.1020. The bar high is 1.1028 and the close is 1.1018.",
                ("Confirmed upside break", "Only a probe above the level"),
                1,
                "The wick crossed, but the close failed the rule. A probe alone does not establish why price moved.",
            ),
            Case(
                "A sweep in this drill needs a low below 1.0900 and a close back above it. The low is 1.0897 and the close is 1.0902.",
                ("The sweep rule is met", "The level was never crossed"),
                0,
                "Both tests passed. Classifying the observation does not predict the next candle.",
            ),
        ),
    ),
    "hypothesis": Skill(
        "Hypothesis · paired SMT",
        "Check both instruments at the same evidence cutoff.",
        (
            Case(
                "At the 09:10 cutoff, a confirmed EURUSD high is available. The matching GBPUSD close is missing. Pairing requires both.",
                ("Record insufficient evidence", "Declare divergence"),
                0,
                "A missing peer cannot confirm non-confirmation. The pair must be aligned and observable.",
            ),
            Case(
                "The drill needs one higher high and one lower high. Both confirmed paired highs rose versus their prior swings.",
                ("Divergence confirmed", "Reject the hypothesis"),
                1,
                "Both moved in the same direction. A different magnitude does not satisfy this divergence rule.",
            ),
        ),
    ),
    "setup": Skill(
        "Setup · candle range theory",
        "Apply a closed-range reclaim rule before looking for a trigger.",
        (
            Case(
                "Reference low 1.0700. The next bar trades at 1.0698 and closes at 1.0699. The setup requires a close back inside the range.",
                ("Reclaim complete", "No reclaim"),
                1,
                "A lower wick alone is insufficient. The close is still below the boundary.",
            ),
            Case(
                "Reference range 1.0700–1.0720. The next closed bar swept 1.0725 and closed at 1.0717. The rule needs a high sweep and return inside.",
                ("Setup only", "Automatic fill"),
                0,
                "The range rule passed. A trigger, risk approval and subsequent executable quote are separate requirements.",
            ),
        ),
    ),
    "trigger": Skill(
        "Trigger · causal timing",
        "Keep signal detection separate from execution.",
        (
            Case(
                "A gap retest requires three closed candles. At 09:02:40 the third M1 candle is still forming.",
                ("Mark a final trigger", "Wait for the close and receipt"),
                1,
                "The third candle can still invalidate the gap. A provisional signal cannot enter a historical decision.",
            ),
            Case(
                "A paper order requires a tick strictly after publication at millisecond 500. Observations arrive at 500 and 501.",
                ("501 is first eligible", "500 is first eligible"),
                0,
                "Equality fails the strict comparison. Other risk and quote checks still apply.",
            ),
        ),
    ),
    "invalidation": Skill(
        "Invalidation · no trade",
        "Name the condition that cancels an idea before entry.",
        (
            Case(
                "The setup expires at 10:30 exclusive. The trigger is confirmed at 10:30. The earlier chart looked convincing.",
                ("Pass and log expiry", "Allow a late exception"),
                0,
                "The time limit was part of the hypothesis. Extending it after seeing the chart changes the experiment.",
            ),
            Case(
                "This exercise invalidates a setup only on a close below 1.0800. The candle touches 1.0798 and closes at 1.0801.",
                ("Invalidated on the wick", "Close rule remains intact"),
                1,
                "Test the written close condition. A separate protective order can follow a different rule.",
            ),
        ),
    ),
    "risk": Skill(
        "Risk · sizing",
        "Calculate the simulated budget and reject missing sizing inputs.",
        (
            Case(
                "Practice equity is $10,000. The per-trade cap is 0.5%. No other constraint is binding.",
                ("$500", "$50"),
                1,
                "0.5% is 0.005. Multiplying $10,000 by 0.005 gives $50 of modeled risk.",
            ),
            Case(
                "A stop is specified in points, but the point value and quantity step are unavailable.",
                ("Block sizing", "Reuse a different pair’s size"),
                0,
                "A distance does not establish a monetary loss or a permitted quantity. Both inputs must be verified.",
            ),
        ),
    ),
    "execution": Skill(
        "Execution · spreads and fills",
        "Reconcile executable sides and incomplete quantities.",
        (
            Case(
                "Synthetic bid 1.08000, ask 1.08020. A market buy has zero modeled slippage.",
                ("Entry at 1.08020", "Entry at 1.08000"),
                0,
                "The simulated buyer pays the ask. The bid would be the exit side for a long.",
            ),
            Case(
                "A simulated order requested 3,000 units. Only 1,000 filled before the remainder was canceled.",
                ("Zero units filled", "1,000 units filled"),
                1,
                "Cancellation affects outstanding quantity. The earlier fill stays in the ledger.",
            ),
        ),
    ),
    "management": Skill(
        "Management · protective exits",
        "Keep open exposure visible during interruptions.",
        (
            Case(
                "New entries are paused while a simulated long remains open. The next valid bid crosses its protective stop.",
                ("Ignore the stop", "Apply protection"),
                1,
                "The entry pause leaves protective processing active. The bid is the long exit side.",
            ),
            Case(
                "A recording ends before a final liquidation quote arrives. One position remains.",
                ("Report unpriced exposure", "Close at the last displayed price"),
                0,
                "A stale observation cannot prove an executable close. Keep the exposure visible.",
            ),
        ),
    ),
    "review": Skill(
        "Review · process and psychology",
        "Evaluate the decision independently of the outcome.",
        (
            Case(
                "A profitable simulation ignored the prewritten expiry rule. How should the process be classified?",
                ("Followed plan", "Deviation"),
                1,
                "Profit does not repair a rule breach. Record the deviation and choose a check for next time.",
            ),
            Case(
                "The first reduction shows cumulative net +$3. The final close shows cumulative net +$5 for the same order.",
                ("One trade, +$5", "Two trades, +$8"),
                0,
                "The final amount already includes the partial exit. Reconcile fees once and count a single close.",
            ),
        ),
    ),
}
