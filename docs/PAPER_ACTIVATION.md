# Change a paper entry rule

Open Learning Journal → Browse methods → Rule changes. In the synthetic example, toggle the final bid close between two and three ticks above the first. The underlying setup is unchanged. The stricter cash rule requires three ticks. Choose Insufficient evidence to see why there may be no change. The lesson runs locally and never submits a command.

## Operator controls

Enable automatic entry filters separately in Paper trading controls after configuring and starting paper trading. This is optional and initially off. A fresh review can stage only the fixed movement filter. USD and INR accounts can each have one staged or active filter at a time. This avoids combining changes that were tested independently in the same pool. Other instruments retain their original rule. Swing and investment changes remain manual.

The underlying [forward study](WALK_FORWARD.md) must match the current code, settings, reconciled account and reserved opportunities. For staging, every one of the five bands must retain all 30 sessions. A review more than six hours old, in a later session, or based on a final holdout ending more than seven days before review cannot stage. A review already published before opt-in is ineligible. The worker consumes reports once. An ineligible result records a retention reason. The first eligible evaluation of each session without a queued or active change records that the original rule remains in use.

A staged change waits through the review session, even across a restart. The first eligible new bar in a later venue session rechecks the report, protocol, account conditions and original input signature. The stage expires after seven calendar days. FX uses the New York opening date. Indian cash uses the venue date in India. Existing positions and pending reservations follow their original management and settlement logic.

The filter requires an absolute change of 20 ticks between the first and last closed FX bid prices in the native setup, or three ticks for Indian cash. The filter can only withhold a new entry. It cannot create a signal, increase quantity, reverse direction, bypass an existing lock, spend another attempt, or change stops, targets or capital limits.

## Suspension and recovery

The worker records a suspension on a matching drift failure, a changed implementation or changed conditions. It also checks the instrument's actual closed paper results since activation before using the rule again. Three consecutive losses or a negative sum over the last ten completed trades cause suspension. These are conservative operating choices, separate from statistical validation. Results collected while an altered rule affects the book cannot establish a fresh baseline comparison. Missing or inconsistent activation evidence blocks new entries for the affected evaluation. Protective work continues.

Use the rollback control on one selection to cancel a staged change or revert an active entry filter. This leaves automatic review enabled. Disable to cancel all stages, revert all active filters and opt out. Rebinding the pool clears consent. Controls reject a stale revision. Refresh after a conflict and inspect the saved change history. Timeline receipts distinguish staging, activation, retention, suspension and rollback.

For software rollback disable the filters first, verify that no stages remain, pause new entry creation and reconcile open work. Keep the paper and study receipts. Roll back the worker, strategy pins, generated inventory and Journal UI together. Historical comparisons can be archived when their implementation changes.

## Evidence limits

The isolated activation test uses a synthetic 150-session comparison from the real validator in place of the archive replay call. Separate tests verify recorded sources, cursor integrity and replay. The examples do not qualify a market feed, establish profitability or authorize any broker action.
