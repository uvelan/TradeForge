# Agents

Open **Agents** in either sidebar. The workspace starts on Forex or the selected Indian exchange. The market selector also supports India and All markets. Each workspace and exchange remembers its own selection when browser storage is available.

## Reading the page

- **Overview** lists the workers supported in the selected market. Select a worker for its role, most recent evidence and health. Search matches the registry description and latest instrument. Worker state can be shared across venues. The connection timestamp shows the most recent API poll in UTC, independent of market data freshness.
- **Live activity** shows published events in reverse receipt order. The browser polls after each five-second interval. Pause freezes the display without stopping any worker. A failed poll marks the previous snapshot stale. Selection alerts are opt-in messages while this page is open. They skip initial history, duplicate selections, future timestamps and decisions at least a minute old.
- **Strategies** expands a trial into its baseline, individual filters, combinations, unavailable candidates and reasons for rejection. Rules can require a spread, movement or peer confirmation. The rules are deterministic and have no learned voting weights.
- **Decisions** explains ranked variants and abstentions. One instrument can produce several candidate decisions. Inspect a decision to view the actual M1 bid bars available at its cutoff and the reasons for inclusion or exclusion. The score uses the historical mean, uncertainty and penalties. A missing score is different from zero. The decision chart never loads current prices in place of frozen inputs.
- **Performance** separates simulated account sessions from hypothetical outcomes. Current paper results retain the original currency. Shadow returns use units of initial risk including the recorded cost allowance. The chart counts each resolved baseline opportunity once. Select a variant to restrict it to that variant's trades. Skipped variants and unresolved outcomes do not count as realized wins or losses. A dash means no applicable measurement.
- **Learning** displays admitted sessions against the registered review target, completed validation reports, development and holdout evidence, drift checks and paper rule changes. This is prospective validation of fixed rules. There is no model-training percentage or automatic authorization to change risk.
- **Diagnostics** shows raw worker health. Off means no active worker for that service. Idle includes waiting for eligible observations. Check means the service reported a problem or a stale monitor. Inspect the underlying recording, provider configuration or evidence before relying on that worker.

## Evidence sources

| Worker | Input | Output |
| --- | --- | --- |
| Paper monitor | Supervised simulated books | Current sessions and paper observations attached to trials |
| Strategy evaluator | Frozen M1 assessments | Rule combinations, features and eligibility |
| Evidence ranking | Candidate cohorts and prior resolved outcomes | Shadow decisions, risk penalties and rejection reasons |
| Outcome review | Registered plans and quotes observed later | Baseline outcomes and variant comparisons |
| Walk-forward review | Registered protocols and admitted samples | Session progress, sealed reports and validation verdicts |
| Paper rule review | Paper activation history | Staged, retained or reversed rules |
| SMT monitor | Configured Forex watch | Last poll and verified, uncorrected MT5 alerts linked to Signal Explorer |

## Scope and storage

The local API adds two GET routes under `/research/api/markets/agents`. The base route returns current telemetry and a bounded history. Append `?stream=rank&before=<receipt>` to page back within a stream. The chart route uses `/chart/<trial receipt>`. Both check the existing local access policy and disable HTTP caching. Research reads verify the receipt hashes and never grant execution authority.

The initial window includes up to 25 receipts per history stream. Use **Load earlier events** to inspect older paper, trial, ranking, shadow, walk-forward and activation records. Paper observations share the trial cursor. The UI bounds expansion after 3,000 older events. SMT uses the latest active alerts. Counts and time filters describe the loaded observations, not a guarantee of lifetime coverage. Current paper sessions and open reviews remain visible independently of historical date filters.

This page does not start a data subscription, create a paper session or activate a strategy. A new profile can have connected services and zero events. Saved Forex prices by themselves do not create decisions. No illustrative cohort is injected into production history.
