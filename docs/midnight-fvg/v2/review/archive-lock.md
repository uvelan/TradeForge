# Additional pre-reveal inputs and predictions

The revised June 3 resting instruction is 134408 / 134350 / 134442. At the second activation 1780476120001 it is resting. It fills at row 24325, 1780476228377, bid/ask 134402/134408, and hits target at row 24493, 1780476367974, 134442/134448, for +34/58 R. The later short remains blocked even though its independent raw fill would have been after this target. Preserve the separate 134403 unfilled control.

I inspected the actual downloaded December 2025 Fair Economy payloads, independent of the acquisition parser and run. SHA-1 in Base32 matched their indexed CDX payload digests. The 20251202064621 JSON has 106 rows, offset-bearing local timestamps and SHA-256 dc9d4f65dd16e8eaae4337f2ebb3249fedd9497ad0b83a1fd6c8911b34e15566. A 20251202080446 XML has 106 rows, SHA-256 644b0693d000d69de2f7112b34dfb1f3b7a2e80457a30ee6c30a08e50bccc28f. The JSON at 09:47:04 UTC has identical bytes to the earlier JSON.

| Raw schedule probe (UTC) | Expectation |
|---|---|
| 2025-12-01 08:00, either pair | UNKNOWN. November 29 CSV represents the preceding week and the December 2 captures are future. |
| 2025-12-02 07:30, both pairs | PASS. The December 2 06:46 snapshot covers the full interval, with no relevant high event. |
| 2025-12-02 09:45, GBPUSD | PASS. The GBP Bailey speech scheduled for 10:00 UTC is missing from the then-visible December 2 08:04 XML. Even the 09:47 JSON omits it. |
| Later revision of the 10:00 speech | December 2 19:07:12 XML, SHA-256 32f08063b04f7de0c083c8c5bddc08e54b97ffc4e77b8adaf3af59dd32577341, is gzipped in the original payload. After decompression its 108 rows include the 10:00am UTC speech as High. This observation cannot retroactively black out 09:45. |
| 2025-12-03 00:00 and 01:00 AUDUSD, independent schedule probes outside NY scan | NEWS_BLACKOUT at both ±30-minute inclusive boundaries of the scheduled 00:30 UTC Australian GDP q/q release (December 2 19:30 NY). GBPUSD has no AUD exposure and should clear here. |

Fixture cases are separately labeled in the initial lock. Additional sampled in-session blackout and June 12 cases depend on the later archives.
