# Company history and corporate actions

Open **India → Data and practice → Company history and corporate actions**. Use **Try a filing correction** to explore the example without writing data. The local research store never fetches the cited pages, adjusts execution prices, posts to holdings or submits orders. An operator must check that the source is reliable and that its terms allow local storage.

## When was a fact available?

The **effective date** selects the period of interest. Listings, industry sectors and index membership include the start and exclude the end. For a filing, the reporting period must have ended. For a corporate action, the ex-date must have arrived. Records outside that interval stay visible with a label. A known future action can therefore be inspected before it takes effect.

The **knowledge cutoff** restricts results to evidence published and received by that instant. Both controls use India time. Leave them empty to use the server clock and its corresponding date. An import today cannot retrospectively populate a snapshot from last year. A missing figure stays unknown.

**Lesson `invest.revisions.v1`** uses simulated times. A company publishes revenue of ₹1,200.00 at 09:00. The system receives it at 09:07. At 09:03 revenue is unknown. A later filing lowers revenue by ₹50.00. Although published at 10:15, it arrives at 10:22. At 10:18 only ₹1,200.00 is available. At 10:22 the answer becomes ₹1,150.00. A historical decision at 10:18 keeps the earlier value.

## Import a permitted file

Choose **Import dated records**, select a local JSON file, check the issuer and count, then confirm permission. The file limit is 1,000,000 bytes. Each import contains 1–100 distinct keys. Each issuer can retain up to 512 versions across all keys. Use stable issuer IDs even when a ticker changes. The first import needs a listing. These synthetic records are suitable for a disposable profile only.

```json
{
  "issuer_id": "SIM-ISSUER",
  "records": [
    {
      "kind": "LISTING", "key": "primary", "venue": "NSE",
      "symbol": "DEMO", "isin": "INE000A01001", "start": "2025-01-01",
      "published": "2025-01-01T09:00:00+05:30", "source": "https://example.org/listing"
    },
    {
      "kind": "FILING", "key": "FY25", "period": "2025-03-31",
      "scope": "CONSOLIDATED", "frequency": "ANNUAL", "currency": "INR", "unit": "PAISE",
      "values": {"revenue": 120000, "net_income": null},
      "published": "2025-05-01T09:00:00+05:30", "source": "https://example.org/filing"
    },
    {
      "kind": "ACTION", "key": "distribution", "action": "DIVIDEND",
      "isin": "INE000A01001", "ex_date": "2025-06-02", "cash_paise": 125,
      "published": "2025-05-16T09:00:00+05:30", "source": "https://example.org/dividend"
    }
  ]
}
```

Select **Review evidence**. The dividend is ₹1.25 per share. Missing payment and record dates remain gaps. Each source must be a public HTTPS reference without credentials, private data, query strings or fragments. The reference is displayed as text. An accepted reference does not certify its contents.

To try a correction, copy the filing's **Record ID**. Keep the same issuer, include only the filing in the next file, add `"replaces"` with that ID, change revenue to `115000` and give the revised publication time and citation. After import select **Review evidence → filing → Inspect revisions**. Repeating the latest identical import adds nothing. A stale predecessor rejects the batch. Correct mistakes by appending a new version. To revert the software, retain the database and remove the reader and import routes together. Older code cannot interpret those new receipts.

## Field guide

| Record | How to represent it |
|---|---|
| LISTING | Supply venue, symbol, ISIN and start. An end needs an end_reason such as DELISTED, SYMBOL_CHANGE, ISIN_CHANGE or MERGER. Close the old interval and add a new key for the successor. An optional listings_id binds the row to a saved dated register. |
| MEMBERSHIP | Use venue, ISIN, index, start and optional end within continuously documented listing dates. |
| SECTOR | Use sector, start and optional end. Intervals cannot overlap for the issuer. |
| FILING | Use ANNUAL or QUARTERLY, STANDALONE or CONSOLIDATED and integer paise. Supported measures include revenue, net_income, operating_cash_flow, capex, debt, cash, equity and ebitda. At least one must be known. |
| SUSPENSION | Supply venue, ISIN, start and optional end. The start is inclusive and the end is exclusive. Only full sessions within a continuous listing are supported. End an open suspension with a revision. |
| ACTION | Supply ISIN, action, ex_date and available record_date and payment_date. DIVIDEND uses cash_paise per share. SPLIT uses old_units and new_units. For BONUS the new units are additional shares. RIGHTS uses the offered units and price_paise. MERGER also needs target_isin and matching terminal listing dates. |

For a repeatable read, retain the issuer, effective day, exact `at_ms` and snapshot `cursor` from `GET /research/api/markets/company-history`. Send all four when reopening the view. The cursor identifies a completed import even when receipt times tie. For `/revisions`, pass issuer_id, key, at_ms and cursor. A cursor of 64 zeroes pins an empty history. If validation fails, reload the evidence and inspect the source and chronology before using it.
