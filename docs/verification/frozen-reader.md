# Frozen paper evaluation reader

Run from the repository root with Python 3.13. Supply the three sealed local directories and the previously checked capture fingerprint. Keep outputs outside version control. The reader emits UTF-8 Markdown by default. Add `--json` for the decision index, individual postings, ready intervals and evidence hashes.

```text
python -X utf8 -B -m research_backend.app.replay.reports.frozen REVIEW FX INDIA --pin SHA256
```

The review directory contains cutoff.json and native.json. Each evaluation directory contains window.json, status.json and completed hour files. FX also has numbered tapes and decision streams. India has events.jsonl. The fingerprint is SHA-256 of the UTF-8 Python `json.dumps(hashes, sort_keys=True)` mapping of logical relative names to lowercase file SHA-256 values. Logical prefixes are review, fx and india. Verify the source independently before trusting that pin. A matching digest only establishes byte identity.

This reader targets the cancelled V3.1 capture before the India session with no tail formations. It replaces hand comparison of hourly files, their receipt hashes and the final partial observations. Unsupported or inconsistent evidence stops this projection. The separate Original and V3 reader remains available. Run no collector to fill gaps.

- Historical `feed_ready` and `ready_samples_ms` preserve the registered V3.1 rule. A gap longer than 2,500 ms interrupts the feed. A skipped one-second slot can fall below this limit. The separate `continuous_ready` and `continuous_samples_ms` require 60 seconds of fresh polls without a missing slot. Both series use actual receipt times and confer no entry permission.
- The recorded decision counts include the partial summary. There is no independent receipt clock for every decision. Actual reservations are reported separately from pre-decision permission.
- Prices are instrument points. Cash amounts are cents or paise in the named ledger. Slippage is already reflected in fills. No cross-book performance total is defined.
- The later native snapshot cannot certify shutdown or cancellation at the cutoff. Missing fields remain unknown. Zero observations during an eligible session cannot be inferred from off-session probes.

Optional `--supplement FILE` reads a separately authenticated JSON array. Each receipt carries the matching `run` and `capture`, a stable `id`, source `sequence`, `event_ms` and `received_ms`. Late receipts remain unresolved in the linked addendum. Missing clocks make the supplemental count unknown. The command never reconciles an account or modifies the frozen capture.

Run `python -m pytest tests/v31/reports` for synthetic checks. Disable the command or revert its isolated commit to withdraw the view. No startup hooks or storage changes are involved.
