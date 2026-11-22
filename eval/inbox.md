# Real samples inbox (T0.8)

Collected 22 Nov 2026 from public pages: news articles, public Telegram channel previews, and AI-generated summaries (CMC AI "Top Stories", a KuCoin AI summary).

**How to read this file**
- `text` is a **short exact excerpt** (the claim, under 15 words) from the source. The full text is at the link. That keeps us within copyright limits and is enough for claim extraction. If you need the surrounding sentence, open the link.
- `written_at` is the publication date shown on the page. If it had to be inferred, that's marked `(inferred)`; please confirm.
- `proposed_claims` and `notes` are **my proposed labels** for T0.9. Confirm or correct them.
- **Gap: tweets (0/10 target).** X can't be crawled without signing in. Please add about 5 tweets yourself (copy the text, date and link), plus about 5 chatbot answers you generate (ask CMC AI, ChatGPT and others "What's BTC/ETH/SOL doing today?").

Mix: 18 article · 3 ai_answer · 4 telegram · 0 tweet.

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

---

## What these real samples taught us (proposed SPEC changes, for Tien to decide)
1. **Fear & Greed has several providers.** Real posts often cite Alternative.me. Add `index_source` and a `cant_check` reason `different_index` (#6, #7).
2. **Data providers differ.** CoinGecko-based dominance and market cap can sit 1–2 points or a few % off CMC (#5, #16). Consider a verdict note "consistent with another provider", or wider tolerances for market-wide metrics.
3. **New claim shapes are common:** thresholds ("falls under $80,000"), intraday lows ("as low as $1,996"), weekly closes, % change of total market cap (#11, #14, #15, #24, #25).
4. **Timing is messy:** intraday timestamps (#1), explicit `as_of` dates (#13), relative days ("Sunday", #15), odd windows ("35 hours", #20), and Telegram labels without a year.
5. **Number formats:** "USD 64,542", "percent", "$2.58T", compact "| +0.6% / −13.1%" lines.
6. **Subjects in the previous clause** ("both tokens", "a single Bitcoin", "reading of 13"): the extractor needs sentence context, not just the matching span.
7. **AI-written market text contradicts itself** (#19: headline vs body vs widget). This is exactly what Receipts is for, and a strong point for the video.
