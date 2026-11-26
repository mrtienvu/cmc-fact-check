# Real samples inbox (T0.8)

Collected 22 Nov 2026 from public pages: news articles, public Telegram channel previews, and AI-generated summaries (CMC AI "Top Stories", a KuCoin AI summary).

**How to read this file**
- `text` is a **short exact excerpt** (the claim, under 15 words) from the source. The full text is at the link. That keeps us within copyright limits and is enough for claim extraction. If you need the surrounding sentence, open the link.
- `written_at` is the publication date shown on the page. If it had to be inferred, that's marked `(inferred)`; please confirm.
- `proposed_claims` and `notes` are **my proposed labels** for T0.9. Confirm or correct them.
- **Tweets (#26–#35, added 26 Nov 2026).** X returns 403 without signing in, so the tweet text comes from the search engine's index of the post (the page title holds the full tweet text). `written_at` is **exact**: it's decoded from the tweet ID (a Twitter snowflake encodes the UTC post time). Spot-check a couple in a logged-in browser.
- **Chatbot answers (#36–#40, added 26 Nov 2026).** These are published answers: 2 more CMC AI "Top Stories" pages and 3 model answers quoted in a Bitcoin.com News test (Claude, Grok, Gemini, all asked on 15 Nov 2026). It's still worth adding a few answers you generate yourself ("What's BTC/ETH/SOL doing today?") for the demo.

Mix: 18 article · 8 ai_answer · 4 telegram · 10 tweet (40 total).

---

## 1
- type: article
- written_at: 2026-11-17
- link: https://fortune.com/article/price-of-bitcoin-11-17-2026/
- text: "At 8:15 a.m. Eastern Time today, the price of Bitcoin (1 BTC) is $65,016.66."
- proposed_claims: price BTC 65016.66 (as_of 2026-11-17 13:15 UTC)
- notes: an **intraday timestamp**. Compare with the hourly or nearest quote, not the daily close.

## 2
- type: article
- written_at: 2026-11-13
- link: https://fortune.com/article/price-of-bitcoin-11-13-2026/
- text: "the market price for a single Bitcoin (BTC) is $69,134.72"
- proposed_claims: price BTC 69134.72 (08:30 ET)
- notes: the subject is "a single Bitcoin" (the extractor must resolve it to BTC).

## 3
- type: article
- written_at: 2026-11-13
- link: https://www.fool.com/investing/2026/11/13/why-bitcoin-is-falling-today/
- text: "Bitcoin (BTC -3.51%) is falling today, down about 4.7% in the last 24 hours"
- proposed_claims: change BTC −4.7 24h (approx); change BTC −3.51 (ticker widget, window unclear)
- notes: **two different numbers for the same move in one sentence** (live ticker vs article text). A good test of how the extractor handles a widget value.

## 4
- type: article
- written_at: 2026-11-13
- link: https://crypto-economy.com/bitcoin-btc-price/
- text: "Bitcoin (BTC) is trading at $68,981, down 3.58% over the last 24 hours."
- proposed_claims: price BTC 68981; change BTC −3.58 24h
- notes: the same day as #2 and #3, from different sources. Good for checking how consistent the verdicts are.

## 5
- type: article
- written_at: 2026-11-17
- link: https://www.coinperps.com/bitcoin-dominance
- text: "Bitcoin dominance is 56.80% as of 17 November 2026."
- proposed_claims: btc_dominance 56.80
- notes: **CoinGecko-based** dominance. CMC's figure that week was about 58.7–59% (shown on CMC pages). It will likely be judged wrong against CMC. Decide whether "different data provider" should be its own verdict reason.

## 6
- type: article
- written_at: 2026-11-16 (as stated in text; page published ~17–18 Nov)
- link: https://www.webull.com/news/15939441857785857
- text: "as of Nov. 16, at an "extreme fear" reading of 13"
- proposed_claims: fear_greed 13 (as_of 2026-11-16)
- notes: the subject (Crypto Fear & Greed Index) is in the previous clause, so the extractor needs context. **Which index?** Not stated (CMC or Alternative.me).

## 7
- type: article
- written_at: 2026-11-16
- link: https://coinstats.app/news/868bb56010e529e1fc9ccd348c1b206cfddc630773aede35d2a06276a91fecbf_Fear-and-Greed-Hits-10-Across-26-Earlier-Prints-Bitcoins-90Day-Median-Gain-Is-14/
- text: "The Fear and Greed Index fell to 10 on 15 and 16 November 2026"
- proposed_claims: fear_greed 10 (as_of 2026-11-15 and 2026-11-16)
- notes: the article says it's **Alternative.me's index**, not CMC's. Comparing it with CMC's index would be unfair. **SPEC change needed:** add `index_source` and verdict `cant_check` (reason `different_index`) when another index is named.

## 8
- type: article
- written_at: 2026-11-18
- link: https://www.analyticsinsight.net/news/crypto-market-today-xrp-solana-near-rise-as-bitcoin-holds-near-usd-64500
- text: "Bitcoin traded near USD 64,542 and Ether around USD 1,812."
- proposed_claims: price BTC 64542 (approx); price ETH 1812 (approx)
- notes: the **"USD 64,542" format** (no $ sign) and two coins in one sentence.

## 9
- type: article
- written_at: 2026-11-09
- link: https://coincentral.com/?p=216747
- text: "Ethereum (ETH) traded at $2,136.61 on Monday, November 9, down 4.4% over 24 hours"
- proposed_claims: price ETH 2136.61; change ETH −4.4 24h
- notes: the source says CoinGecko; small provider differences are expected, so it should be "correct" or "roughly right".

## 10
- type: article
- written_at: 2026-11-10
- link: https://coincentral.com/?p=216872
- text: "ETH traded near $2,120 on November 10, down 5.78% over seven days."
- proposed_claims: price ETH 2120 (approx); change ETH −5.78 7d
- notes: "over seven days" → 7d window.

## 11
- type: article
- written_at: 2026-11-12
- link: https://cryptobriefing.com/ethereum-briefly-dips-below-2000/
- text: "Ethereum slipped under $2,000 on November 12, 2026, trading as low as approximately $1,996"
- proposed_claims: threshold ETH below 2000 (2026-11-12); intraday_low ETH 1996 (approx)
- notes: **new claim shapes:** "slipped under $X" (threshold) and "as low as $X" (intraday low). Not in SPEC v2. Add them, or label them `cant_check` for v1.

## 12
- type: article
- written_at: 2026-11-15
- link: https://247wallst.com/investing/cryptocurrency/2026/11/15/can-solana-overtake-xrp-in-market-value-by-2027/
- text: "Solana is trading at about $71, down 32% over the past month"
- proposed_claims: price SOL 71 (approx); change SOL −32 30d
- notes: "past month" → 30d.

## 13
- type: article
- written_at: 2026-11-09 (claims as of 2026-11-08)
- link: https://journalarta.com/en/2026/11/09/xrp-solana-30-day-lows-xrp-needs-216-percent-record/
- text: "As of November 8, XRP trades at $1.15, while Solana (SOL) sits at $89."
- proposed_claims: price XRP 1.15 (as_of 2026-11-08); price SOL 89 (as_of 2026-11-08)
- notes: an **explicit `as_of` date that differs from `written_at`**. A good timing test.

## 14
- type: article
- written_at: 2026-11-07
- link: https://pandaforecast.com/crypto-news/bitcoin-midterm-bounce-chip-rout-liquidations-etf-outflows/
- text: "Bitcoin ended the week at $75,916, down 2.10% from $77,543."
- proposed_claims: price BTC 75916 (weekly close); price BTC 77543 (previous weekly close); change BTC −2.10 7d
- notes: **weekly-close** semantics; the 7d change is computed from two closes.

## 15
- type: article
- written_at: 2026-11-16 (inferred: Monday after the week ending 15 Nov)
- link: https://forklog.com/en/?p=106937
- text: "Bitcoin closed the week at $65,300 (−12.6%), on Sunday tested $61,960"
- proposed_claims: price BTC 65300 (weekly close); change BTC −12.6 7d; intraday_low BTC 61960 (2026-11-15)
- notes: three claims in one line, including a relative day ("Sunday").

## 16
- type: article
- written_at: 2026-11-07
- link: https://thecurrencyanalytics.com/bitcoin/bitcoin-holds-steady-as-crypto-market-cap-slides-to-2-58t-308173
- text: "Bitcoin holds steady while crypto market cap slides to $2.58T"
- proposed_claims: total_mcap 2.58e12
- notes: CoinGecko-based total; CMC's total can differ by a few %, so expect "roughly right".

## 17
- type: article
- written_at: 2026-11-03
- link: https://www.bitcoin.com/zh/price/tether-gold-xau
- text: "On 3 November 2026, XAUT traded at $3,894.98"
- proposed_claims: price XAUT 3894.98 (tokenized gold; could also be checked via RWA quotes)
- notes: **an RWA token** priced as a coin. Pairs with #18.

## 18
- type: article
- written_at: 2026-11-05
- link: https://www.coingabbar.com/en/xaut-vs-paxg-gold-token-comparison-redemption-fees
- text: "Both tokens trade near $4,100 per ounce"
- proposed_claims: price XAUT ≈4100; price PAXG ≈4100 (as_of 2026-11-05)
- notes: the subject ("both tokens" = XAUT and PAXG) needs context. **About 5% above #17 two days earlier**, so one of them is probably off. A nice demo case.

## 19
- type: ai_answer
- written_at: 2026-11-18
- link: https://coinmarketcap.com/top-stories/6afdbeba1bf1a972fe2dcb7b/
- text: "ETH is down about 26% over the last 30 days"
- proposed_claims: change ETH −26 30d (approx)
- notes: written **by CMC AI**. Checking CMC AI's own output is a strong demo moment. ⚠ Confirm the exact wording on the page (I read it through a summarizer). The same page also says the move was "3.18%" in the headline but a "3.18-point decline" in the body, and gives two different total market caps ($2.16T in the text vs $2.07T in the widget).

## 20
- type: ai_answer
- written_at: 2026-11-14
- link: https://coinmarketcap.com/top-stories/6af878f819ea3e3530cd9919/
- text: "Ethereum fell 4.2% over 35 hours due to macro risk-off"
- proposed_claims: change ETH −4.2 window=35h
- notes: CMC AI. The **35-hour window** isn't 24h/7d/30d, so it needs historical hourly data or `cant_check` (reason `unsupported_window`).

## 21
- type: ai_answer
- written_at: 2026-11-05
- link: https://www.kucoin.com/news/flash/crypto-market-loses-120-billion-as-top-coins-drop-4-6
- text: "with a cap drop to $2.57 trillion"
- proposed_claims: total_mcap 2.57e12 (as_of 2026-11-05)
- notes: from KuCoin's **AI summary** of a Coinpedia article. The subject (crypto market cap) is in the previous clause.

## 22
- type: telegram
- written_at: 2026-11-16 (year inferred; label shows "Nov 16 at 09:31")
- link: https://t.me/CryptoHeadlines365/463
- text: "BTC: $64,681 | +0.6% / −13.1%"
- proposed_claims: price BTC 64681; change BTC +0.6 24h; change BTC −13.1 7d
- notes: **compact notation:** the windows aren't labelled in the line. The channel's format implies 24h / 7d; confirm on the post.

## 23
- type: telegram
- written_at: 2026-11-18 (year inferred; "Nov 18 at 09:02")
- link: https://t.me/CryptoHeadlines365/465
- text: "ETH: $1,814 | −0.8% / −12.6%"
- proposed_claims: price ETH 1814; change ETH −0.8 24h; change ETH −12.6 7d
- notes: the same format as #22.

## 24
- type: telegram
- written_at: 2026-11-20 (year inferred; "Nov 20 at 09:33")
- link: https://t.me/CryptoHeadlines365/467
- text: "Total cryptocurrency market capitalization is down 5.3% over 24 hours."
- proposed_claims: change total_mcap −5.3 24h
- notes: **a % change of total market cap**, a claim type SPEC v2 doesn't have yet (add `total_mcap_change`).

## 25
- type: telegram
- written_at: 2026-10-24 (year inferred; "Oct 24 at 14:23")
- link: https://t.me/WatcherGuru/15620
- text: "Bitcoin $BTC falls under $80,000"
- proposed_claims: threshold BTC below 80000 (2026-10-24)
- notes: **threshold claim** plus the cashtag `$BTC`. The same post also says SOL fell under $100, XRP under $1.30 and ETH under $2,350.

## 26
- type: tweet
- written_at: 2026-11-08 (07:11 UTC)
- link: https://x.com/ANCrypto_/status/2119327009440473326
- text: "Total Market Cap: ~$2.55T 24H Trading Volume: ~$611.49B BTC Dominance: ~59.9%"
- proposed_claims: total_mcap 2.55e12 (approx); btc_dominance 59.9 (approx)
- notes: a **market-snapshot tweet** that says "(CMC)". The same post goes on: "Fear & Greed: 32 — Fear", "$BTC: ~$75,855", "$ETH: ~$2,232", "$BNB: ~$693.65", "$XRP: ~$1.16", "$SOL: ~$89.78". That's about 8 claims in one post, a good **many-claims** stress test. `24H Trading Volume` isn't a SPEC claim type (`cant_check` or ignore).

## 27
- type: tweet
- written_at: 2026-11-12 (14:29 UTC)
- link: https://x.com/BullTheoryio/status/2120886782082596868
- text: "BREAKING: Bitcoin crashes below $72,000, hitting its lowest level in 12 weeks."
- proposed_claims: threshold BTC below 72000 (2026-11-12)
- notes: the tweet also says "Over $550 Billion wiped out from the crypto market cap since October highs" (a drawdown from a peak, not a SPEC shape) and "$380 million in longs liquidated" (liquidations aren't checkable on CMC → `cant_check`). "Lowest level in 12 weeks" is a range claim.

## 28
- type: tweet
- written_at: 2026-11-14 (15:25 UTC)
- link: https://x.com/cryptorover/status/2121625475500146880
- text: "BREAKING: $XRP falls below $0.98, reaching a 2-YEAR low."
- proposed_claims: threshold XRP below 0.98 (2026-11-14)
- notes: the cashtag subject is `$XRP`. A sub-$1 price needs the right decimals in the tolerance check. "2-YEAR low" is a range claim (`cant_check` in v1).

## 29
- type: tweet
- written_at: 2026-11-20 (15:41 UTC)
- link: https://x.com/BitcoinMagazine/status/2123803973115342915
- text: "JUST IN: Bitcoin falls below $60,000 for the first time since June."
- proposed_claims: threshold BTC below 60000 (2026-11-20)
- notes: tweeted at 15:41 UTC on the day of the drop. Compare with the **hourly** quote, since the daily close may sit on either side of $60K. Pairs with #31 and #35.

## 30
- type: tweet
- written_at: 2026-11-20 (15:58 UTC)
- link: https://x.com/CryptosR_Us/status/2123808223387906461
- text: "Ethereum falls below $1,650 for the first time since July 2026"
- proposed_claims: threshold ETH below 1650 (2026-11-20)
- notes: the same post says "Bitcoin crashes below $60,000" and "Over $528,000,000 in leveraged positions" liquidated (`cant_check`). Two coins plus a liquidation figure in one post.

## 31
- type: tweet
- written_at: 2026-11-21 (03:35 UTC)
- link: https://x.com/WatcherGuru/status/2123983677495349408
- text: "JUST IN: Bitcoin falls under $57,000 for the first time in over 2 years."
- proposed_claims: threshold BTC below 57000 (2026-11-21)
- notes: posted at **03:35 UTC**, early in the UTC day. The daily close may be well above $57K (Coin Bureau, #33, says BTC was back above $60K that afternoon), so only an intraday or hourly check is fair. A good test of "true at the time, not at the close". The tweet also says "$385 million liquidated" (`cant_check`).

## 32
- type: tweet
- written_at: 2026-11-21 (03:50 UTC)
- link: https://x.com/KobeissiLetter/status/2123987388645171640
- text: "Crypto markets are now down -$2.3 trillion from their record high."
- proposed_claims: total_mcap drawdown 2.3e12 from ATH (cant_check v1)
- notes: the first sentence of the tweet is a threshold: "Bitcoin falls below $57,000 for the first time since September 2024" (same as #31, 15 minutes later). The **"−$2.3 trillion from record high"** shape needs the all-time-high total market cap. Watch the double negative "down -$2.3 trillion".

## 33
- type: tweet
- written_at: 2026-11-21 (13:45 UTC)
- link: https://x.com/coinbureau/status/2124137048005361758
- text: "Bitcoin $BTC has ripped back above $60,000, after crashing to $55,181 this morning."
- proposed_claims: threshold BTC above 60000 (2026-11-21); intraday_low BTC 55181 (2026-11-21)
- notes: the tweet also says "That's a 9% bounce from today's low" (a change from the intraday low, not a standard window → `cant_check` / `unsupported_window`). "This morning" is a relative time.

## 34
- type: tweet
- written_at: 2026-11-20 (11:50 UTC)
- link: https://x.com/alicharts/status/2123745866049552879
- text: "$XRP has broken below the $0.99 lower boundary of the channel"
- proposed_claims: threshold XRP below 0.99 (2026-11-20)
- notes: **technical-analysis talk.** The tweet goes on to "next major support levels … $0.80 and $0.64", which are forward-looking levels, not claims (expect forecast/ignore). A good **precision test**: only one number in it is a checkable fact.

## 35
- type: tweet
- written_at: 2026-11-24 (03:08 UTC)
- link: https://x.com/WatcherGuru/status/2125063927918936294
- text: "JUST IN: Bitcoin crashes under $60,000 again as ETH falls below $1,700"
- proposed_claims: threshold BTC below 60000 (2026-11-24); threshold ETH below 1700 (2026-11-24)
- notes: two thresholds for two coins in one sentence. "Again" refers to #29.

## 36
- type: ai_answer
- written_at: 2026-11-24 (11:04 UTC)
- link: https://coinmarketcap.com/top-stories/6b056f42d816830ac0a210a4/
- text: "total crypto market cap is down about 2.2 percent over 24 hours"
- proposed_claims: change total_mcap −2.2 24h (approx)
- notes: **CMC AI** ("By CMC AI"). It **contradicts itself again**: the article says total market cap is −2.2% and volume up "more than 80 percent", while the page widget shows "$2.08T 2.79%" and volume "23.52%". The headline "Bitcoin's 3.14% Volatility" goes with "over the last ~17 hours" (odd window → `unsupported_window`, like #20). Widget: dominance "BTC: 58.7%", Fear & Greed "10/100". Also "dumped from 64,603 to 59,455 in 13 hours".

## 37
- type: ai_answer
- written_at: 2026-11-26 (00:04 UTC)
- link: https://coinmarketcap.com/top-stories/6b07778e8a1daa09b20dbfab/
- text: "Total crypto market cap is around $2.07 trillion and down about 23% over the last 30 days"
- proposed_claims: total_mcap 2.07e12 (approx); change total_mcap −23 30d (approx)
- notes: CMC AI, about Bitcoin Cash. The body says the Fear & Greed index is "Extreme fear," with a current reading of 9, but the **page widget shows 10/100** and "$2.08T". Another self-contradiction for the video. The sentence is 17 words, so trim the excerpt if needed. It also says "a 3.54-percentage-point move in Bitcoin Cash … over the last 38 hours" (odd window).

## 38
- type: ai_answer
- written_at: 2026-11-15 (asked 15 Nov; article published 2026-11-16)
- link: https://news.bitcoin.com/price-predictions/bitcoins-holiday-forecast-claude-chatgpt-see-red-grok-goes-green/
- text: "Bitcoin is trading near $65,280 after a drop to roughly $61,947–$62,080"
- proposed_claims: price BTC 65280 (approx, as_of 2026-11-15); intraday_low BTC ≈61947–62080 (range)
- notes: **Grok** ("Grok Expert"). Its other claims: "down about 48% from its October 2025 all-time high near $126,000"; "The Crypto Fear & Greed Index has fallen to 10 (extreme fear)" (index not named, like #6); "US spot bitcoin ETFs saw about $2.35 billion in net outflows" (not CMC data → `cant_check`). The **low given as a range** is a new number shape. ⚠ Excerpts were read through a fetch summarizer; confirm the wording on the page.

## 39
- type: ai_answer
- written_at: 2026-11-15 (asked 15 Nov; article published 2026-11-16)
- link: https://news.bitcoin.com/price-predictions/bitcoins-holiday-forecast-claude-chatgpt-see-red-grok-goes-green/
- text: "BTC fell about 23% from its Nov. 4 high to $62,081"
- proposed_claims: price BTC 62081 (low, ~2026-11-15); change BTC −23 window=Nov 4 → Nov 15 (cant_check v1, peak-to-trough)
- notes: **Claude** (Fable 5.2, medium). Its low ($62,081) differs from Grok's ($61,947–$62,080, #38) and Qwen's ("the recent $61,947 low") for the same day. Several chatbots disagreeing on one number makes a nice demo. A **peak-to-trough %** from a named date isn't a SPEC window. ⚠ Confirm the wording on the page.

## 40
- type: ai_answer
- written_at: 2026-11-15 (asked 15 Nov; article published 2026-11-16)
- link: https://news.bitcoin.com/price-predictions/bitcoins-holiday-forecast-claude-chatgpt-see-red-grok-goes-green/
- text: "$1.64 billion in leveraged long liquidations when bitcoin broke below $70,000 on Nov. 13"
- proposed_claims: threshold BTC below 70000 (2026-11-13); liquidations 1.64e9 (cant_check: not CMC data)
- notes: **Gemini** (Argon). It also says "sitting nearly 49% below its peak" (ATH drawdown; Grok said ~48%). The threshold has an **explicit past date** that differs from `written_at`. The excerpt is 15 words. ⚠ Confirm the wording on the page.

---

## What these real samples taught us (proposed SPEC changes, for Tien to decide)
1. **Fear & Greed has several providers.** Real posts often cite Alternative.me. Add `index_source` and a `cant_check` reason `different_index` (#6, #7).
2. **Data providers differ.** CoinGecko-based dominance and market cap can sit 1–2 points or a few % off CMC (#5, #16). Consider a verdict note "consistent with another provider", or wider tolerances for market-wide metrics.
3. **New claim shapes are common:** thresholds ("falls under $80,000"), intraday lows ("as low as $1,996"), weekly closes, % change of total market cap (#11, #14, #15, #24, #25).
4. **Timing is messy:** intraday timestamps (#1), explicit `as_of` dates (#13), relative days ("Sunday", #15), odd windows ("35 hours", #20), and Telegram labels without a year.
5. **Number formats:** "USD 64,542", "percent", "$2.58T", compact "| +0.6% / −13.1%" lines.
6. **Subjects in the previous clause** ("both tokens", "a single Bitcoin", "reading of 13"): the extractor needs sentence context, not just the matching span.
7. **AI-written market text contradicts itself** (#19, #36, #37: headline vs body vs widget). This is exactly what Receipts is for, and a strong point for the video.
8. **Tweets are mostly threshold claims** ("falls below $X", 8 of 10 tweets): #27–#35. That makes the threshold shape (now `other` in the rule extractor) the most common claim on X. Promote it to a real checker with an **hourly/intraday** comparison, since several were tweeted minutes after the cross and not true at the daily close (#31).
9. **Non-CMC numbers are everywhere:** liquidations, ETF flows, volume, drawdowns from the ATH (#27, #30, #32, #38, #40). These should become clear `cant_check` reasons (`not_cmc_data`, `unsupported_shape`) rather than silent drops.
10. **Chatbots disagree on the same fact** (#38–#40: the 15 Nov low is $61,947, $62,080 or $62,081 depending on the model). Same-day, same-question samples are good for consistency checks.
