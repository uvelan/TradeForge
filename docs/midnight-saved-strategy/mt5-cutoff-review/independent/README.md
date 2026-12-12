# Independent MT5 cutoff and recorded evidence review

**PASS** on [c1a4119](https://github.com/uvelan/TradeForge/commit/c1a4119ca3876d99d99ef144207284b44185846a). I fixed the [inputs and expectations](expectations.md) before seeing the implementation receipts. I ran public HTTP requests and Chromium against the reviewed [c750fc6](https://github.com/uvelan/TradeForge/commit/c750fc6365e0cc61999cbc70482a32941d8f561a) and the correction. Both used the original December 9 fixture. These are disposable generated market and paper fixtures. No connected terminal, broker order, production fill, or private market archive was used.

| Journey | Reviewed behavior | Corrected behavior |
| --- | --- | --- |
| Event search and knowledge cutoff | Searching the market close found the confirmation. An as-of view also returned it one and eight seconds after the close. Both tested paper actions filled, and the early export published a package. | The market search still finds 10:30Z. As-of at 10:30:01Z and 10:30:08Z hides confirmation. Equality at 10:30:09Z and one second later admit it. At the early cutoff both public paper and export routes refuse the request with zero writes. At equality the same valid recorded-price inputs produce one simulated fill and one package. |
| Linked snapshot | Both the early request and the eligible 10:31Z request returned HTTP 409. | 10:30:01Z returns 409 and writes nothing. 10:31Z saves and reopens. Chromium shows the market close, knowledge at 10:30:09Z and the frozen cutoff. It displays no unavailable warning. |
| Evidence Inspector replay | The ordinary candle, confirmation and reopened bookmark printed broker labels as UTC. | Scrubbing, jumping, bookmarking, saving, reloading and reopening retain native indices and session/event IDs. Chromium shows the ordinary 10:21Z open, 10:29Z confirmation bar open, 10:30Z market close and 10:30:09Z revision knowledge. |
| Signal-only completed plan | Decision review returned HTTP 409 with “Original candle pin unavailable.” | An early blind prompt hides the signal and lanes. An eligible prompt returns both original 10-bar lanes. Their reconstructed OHLC hashes match the source checksums. The lanes identify the revision receipt as their evidence basis. After assessment and an API process restart, the saved phase and prompt hash match. |

[Reviewed public API and Chromium readbacks](before.json) · [Corrected public API and Chromium readbacks](after.json). The extra BI5 price input for the two paper actions was generated independently of the signal. The test used the normal import, archive pin, ledger and executable quote checks.

## Controls

- The [revision probes](revision-controls.json) changed a previously captured bar in a second poll. The original confirmation remains visible at 10:31:29Z. At 10:31:30Z the corrected revision appears. A linked correction snapshot rejects the preceding second and accepts equality, retaining its UTC transition unchanged.
- A reviewed-format confirmation with a matching trusted alert becomes knowable at the alert receipt. Without a receipt it remains excluded. Later publication delays knowledge until that publication. Legacy rows and an old snapshot retain their original bytes. A damaged or missing capture returns 409 in decision review.
- Chromium independently repeated the same replay journey on [summer Helsinki](after-summer.json), an [undocumented broker](after-unknown.json) and a [UTC archive](after-archive.json). Unknown labels are explicitly marked as broker time with UTC unverified. The unknown-clock snapshot still admits the trusted observation at equality. The archive-backed decision review continues to resolve both original 10-bar partitions. The corresponding [summer](before-summer.json), [undocumented](before-unknown.json) and [archive](before-archive.json) baseline receipts are retained.

## Repeat

Run [verify.py](verify.py) with Python from any directory to check these saved receipts. To regenerate them, use each tested checkout as the current directory and point the commands below at the scripts in this evidence folder. The Python environment needs the project dependencies. The checkout needs its frontend dependencies and installed Playwright Chromium. The probes block the MT5 Python module and use temporary servers and databases.

```powershell
$sha = git rev-parse HEAD
& $py -B "$evidence/probe.py" --out "$out/winter.json" --rev $sha --browser
foreach ($kind in 'summer','unknown','archive') {
    & $py -B "$evidence/clock_controls.py" $kind "$out/$kind.json"
}
& $py -B "$evidence/revision_controls.py" "$out/revision-controls.json"
& $py -B "$evidence/verify.py"
```

The independent checks cover the four reported journeys and the controls above. Hosted CI, the full repository suite and private historical calendar/pagination acceptance were outside this independent run.
