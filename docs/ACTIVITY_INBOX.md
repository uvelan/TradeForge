# Activity inbox

Choose the bell in either market header. The same local timeline appears in Forex and India. The newest twenty events are shown first, with India time and a durable sequence number. This inbox covers the shared paper account, company history imports, and rolling observation. Existing historical recording alerts, study notices and the independent service health reader remain available in their original views.

**Every transition stays local by default.** The original write, event and channel requests commit together. No external call belongs to that transaction. Losing a connection to a notification service cannot execute a trade or undo a fill. A database failure can still prevent the local write. Inspect the last committed receipt before retrying an operation.

## Follow, inspect and rewind

- **Older** and **Newer** let you inspect the current delivery status of past events. Expand **Event evidence** to see the exact stage, lesson ID and receipt reference.
- **Replay through this event** sets the last visible sequence and hides current delivery results. **Follow latest** restores the live view. The open panel checks for updates every four seconds.
- A disconnected browser can request a bounded page from `GET /research/api/markets/events?after=40&limit=20`. Resume at the last returned sequence. A request with `through=50` stops at that sequence and removes delivery state. For a fresh snapshot use `?recent=true&limit=20`. If the cursor or receipts are inconsistent, check the database and reload the latest available events.

## Choose notifications

Open **Delivery settings**. The local inbox always receives events. Desktop and mobile are separate opt-ins. Empty stage, symbol and severity filters allow everything. If several filters are set they must all match. Symbol filters exclude events with no symbol. Enter exact codes from the evidence panel. For example, `RESERVED, OPEN, REDUCED, CLOSED, EXIT_REJECTED` selects paper stages. Add `FEED_GAP` and `FEED_AVAILABLE` to include interruptions and recovery. Restricting these to `EURUSD, INFY` suppresses unrelated activity on the optional channels.

**Desktop** needs a trusted open tab with notification permission. The browser asks for permission on an explicit save. A denied tab leaves pending work available to other approved tabs. A delivered desktop receipt records acceptance by the browser. It cannot prove that an operator read the notification.

**Mobile** is optional. It requires Windows user protection, a Telegram bot token and a positive private chat ID. Saving a recipient stores it under the current Windows user for this profile. Select Mobile and save the preferences separately to enable future deliveries. Saving a replacement recipient requires fresh consent. Forgetting the recipient removes the credential and invalidates the binding. Never paste a token into a report, lesson, URL field or log. For a configured recipient the manual API uses the [Telegram bot sendMessage method](https://core.telegram.org/bots/api#sendmessage). The message includes mode, severity, an approved stage label and an optional group count. The local reason, symbol, account, trade amounts, source paths and receipt keys stay off this channel. The server never accepts user-composed message text.

## Lesson · events.delivery.v1

Suppose a paper entry fills at event 41 while the desktop endpoint is unavailable. On reconnect, inspect the event. The position exists once even if delivery needs multiple attempts. If the next event is an exit, replay through 41 to inspect the entry before seeing its outcome. A missing message alone cannot establish that the trade was rejected.

| State | Meaning |
|---|---|
| Delivered | The inbox stored the event or the selected channel acknowledged the attempt. |
| Disabled or filtered | The event did not qualify for that channel. |
| Queued or sending | Work is pending or a worker holds a time-limited claim. |
| Retry | A recoverable failure allows a later attempt. Ordinary retry delays are five and thirty seconds. A rate limit can extend the delay. |
| Failed | Attempts are exhausted or the failure requires review. An uncertain mobile acknowledgement is terminal because the message may already have arrived. |
| Superseded | A setting or recipient change invalidated the earlier request. |

The queue limits each channel to one claim per second. Identical informational updates may share a delivery in groups of up to five within thirty seconds. Critical events retain individual delivery IDs. The timeline always retains the individual events. Desktop notifications use the same display tag across retries. External delivery does not guarantee exactly-once viewing.

## Recovery

Turn off optional channels and forget the saved mobile recipient before restoring an older database to its original path. A full restore can bring back both a valid earlier consent record and pending deliveries. Isolate provider and network access until reviewing the recovered profile. Inspect the timeline and confirm the intended settings before adding a new recipient. An in-place rollback of only the mutable preferences cannot override the latest saved decision.

To revert this feature, disable desktop and mobile, forget the recipient, stop the manual API and retain the event records, outbox and original business receipts together. The operator should review undelivered critical events locally before reverting. No scheduled task is installed.

The [storage tests](../research_backend/tests/test_event_store.py), [isolated channel tests](../research_backend/tests/test_event_mobile.py) and [browser exercises](../frontend/e2e/event-inbox.spec.ts) use synthetic data. They do not qualify real desktop permissions, a real Telegram recipient or service availability.
