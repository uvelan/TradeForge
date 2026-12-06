# June 12 marked originals

Burgundy identifies the replay candles and gold marks the drawn entry. The original drawings use FP Markets (GBP) and OANDA (AUD). The replay uses MetaQuotes-Demo. Times are New York (UTC−4). A candle labelled 02:09 is evaluated at 02:12. The position box time is approximate.

Each chart links to its frozen decision records and the replay response at the marked bars. The JSON opens on GitHub. Interactive replay links use the local TradeForge preview on port 4187. Evidence prices in the candle fields are in USD. Integer prices in the detector records are in units of 0.00001 USD.

## 01 · GBP/USD short

The first two short candidates stopped at the UK GDP blackout. At the later drawn structure break and entry, there was no armed short and no fresh touch of a bearish 15-minute gap. Drawn entry 1.34059 at approximately 02:39.

[![01 · GBP/USD short, marked original](01-gbp-short.png)](01-gbp-short.json)

[Full-size chart](01-gbp-short.png) · [Frozen evidence and marked-bar checks](01-gbp-short.json) · [02:00–02:03 NEWS_BLACKOUT](http://127.0.0.1:4187/?midnight=GBPUSD/2026-06-12/strict&case=8d5217cf18837a7ad92d&at=1781244180&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad) · [02:09–02:12 NEWS_BLACKOUT](http://127.0.0.1:4187/?midnight=GBPUSD/2026-06-12/strict&case=1c82a628d1eb29034584&at=1781244720&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad)

## 02 · AUD/USD long

The 03:33 candle reclaimed 0.70229 but lacked a bullish 15-minute gap reaction. The 03:36 candle closed at 0.70215, below its 0.70219 sweep level. By the drawn entry the low of 0.70235 was above the existing 0.70210 session low. Drawn entry 0.70252 at approximately 03:54.

[![02 · AUD/USD long, marked original](02-aud-long.png)](02-aud-long.json)

[Full-size chart](02-aud-long.png) · [Frozen evidence and marked-bar checks](02-aud-long.json) · [03:33–03:36 NO_15M_REACTION](http://127.0.0.1:4187/?midnight=AUDUSD/2026-06-12/strict&case=d651b88a18653394d9af&at=1781249760&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad) · [03:36–03:39 NO_SWEEP](http://127.0.0.1:4187/?midnight=AUDUSD/2026-06-12/strict&case=7b16a917a43786c95455&at=1781249940&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad)

## 03 · AUD/USD short

The 02:09 candle pierced the prior London high of 0.70357 and closed at 0.70388. Strict needed a close below that level on the sweep candle. At the drawn entry there was no armed short and no fresh bearish 15-minute gap touch. Drawn entry 0.70360 at approximately 02:27.

[![03 · AUD/USD short, marked original](03-aud-short.png)](03-aud-short.json)

[Full-size chart](03-aud-short.png) · [Frozen evidence and marked-bar checks](03-aud-short.json) · [02:09–02:12 NO_SWEEP](http://127.0.0.1:4187/?midnight=AUDUSD/2026-06-12/strict&case=00a6ed0eba627ffc232f&at=1781244720&run=3da4e164a0a91f1e1d4178ace09940805fb9729a8ce0d8f46675e148b91db8ad)
