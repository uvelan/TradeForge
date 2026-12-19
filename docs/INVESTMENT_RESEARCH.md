# INR investment studies

In Portfolio, open **Swing and investments → Worked example → Investment research**. This independent synthetic example uses the same position reducer, metrics and allocation comparison as a named study. It creates no book or journal entry. Compare target weights, then test concentration limits.

On 4 February 2026, the example has ₹7,995 in cash and 20 Alpha shares valued at ₹105 each. Selling five and adding 25 Bravo shares at ₹80 produces gross turnover of ₹2,525. The illustrative fee assumption of 0.15% plus ₹1 per change costs ₹1.79 and ₹4.00 respectively after rounding each charge up. Proposed net assets are ₹10,089.21. Only ₹5,991 is available. The ₹523.21 sale proceeds are unsettled. The second case breaches issuer and sector caps. Both cases show hypothetical movements.

## Study a local paper book

1. Open **My portfolios**, load a dedicated INR investment simulation and select **Latest**. Supply a raw closing session for each open holding and settle pending instructions first. Prior INR swing activity requires a separate simulation. An intraday win target has no role here.
2. Import permitted dated issuer histories in the company register. For the selected day supply listings, sector, membership and comparable annual filings. Reconcile corporate action receipts and their corrections. A manually reproduced action cannot substitute for a matching company receipt.
3. Open **Investment research**. Include current and former holdings for entitlement checks. Supply up to 24 distinct issuers, one listing per issuer. Enter the closing price in rupees, outstanding shares, target percentage and a public source. Record a thesis, counterevidence, governance evidence and future review date. Inputs are private research assumptions. No reference is fetched.
4. Set the maximum issuer, sector, invested and turnover percentages, the minimum rebalance threshold and estimated charges. A candidate missing a required input stays unchanged. Prices, shares outstanding, governance and benchmark inputs are unverified operator assumptions. The display is hypothetical. No result can create an order or grant a price permission.
5. Optionally supply dated positive integer levels for one INR total-return index in a consistent scale. Include the final book date and all intervening transfer dates. Every comparison date needs a positive fully marked value. Marked INR accounts include unsettled claims. Transfers are treated as period-end flows. Deposits and withdrawals are reported gross. INR conversion fees remain expenses. Drawdowns cover the supplied observations only.
6. Preview and inspect the reasons for each alternative. Save only if you wish to retain these figures. The private journal rechecks the book head and evidence at save time. An exact retry reopens the original record. The list shows the latest 25 studies. The original record remains retrievable by portfolio name and receipt.

## Reading the evidence

Annual figures use the selected consolidation scope and the latest available head of each filing by the earlier of the current clock and the simulated day end in India. The prior comparison needs the matching previous annual period. Valuation uses supplied market capitalization calculated from the raw price and shares outstanding. Free cash flow subtracts nonnegative capital spending from operating cash flow. Missing or noncomparable inputs stay unknown. The screen flags annual periods over 550 days old and reports sector peers only among eligible rows. These checks assess coverage. They do not establish investment merit.

Portfolio exposure is measured again after estimated charges. Displayed exposure rounds up to whole basis points. Whole-share changes round toward the existing position. The limits compare exact amounts. A blocked case retains its hypothetical cash shortfall. Withdrawn or ineligible amounts cannot fund another purchase.

## Verification and recovery

Run the focused investment, company history and paper holdings tests against a disposable profile. The browser journey verifies a concentration failure, an unavailable issuer and a saved no-action result. The PostgreSQL rehearsal checks journal save, retry and reopening against unchanged portfolio data. Revert this feature with a matching backup if necessary. Its research receipts use a separate private namespace under the holdings prefix. They never alter the event hashes of an existing book.
