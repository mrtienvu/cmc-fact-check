# CMC API notes

Rule: use only what's in this file. Each line has a source tag:
`[docs]` official docs (read 2026-11-22) · `[docs:pricing]` the plan matrix on the pricing page (read from icons in the page HTML, so less certain) · `[team:X]` reported in another hackathon team's public write-up (**unverified** until T0.5) · `[probe]` confirmed by our own live probe (T0.5).

Base URL `https://pro-api.coinmarketcap.com`, header `X-CMC_PRO_API_KEY`. Docs index: https://pro.coinmarketcap.com/llms.txt (append `.md` to doc pages for Markdown).

Source shorthand:
- **REF** = `https://coinmarketcap.com/api/documentation/pro-api-reference/<path>.md`
- **ERR** = https://coinmarketcap.com/api/documentation/guides/errors-and-rate-limits.md
- **STD** = https://coinmarketcap.com/api/documentation/guides/standards-and-conventions.md
- **PRICING** = https://coinmarketcap.com/api/pricing/
- **CL** = https://coinmarketcap.com/api/documentation/changelog.md

---

## 0. Basic plan first (keys are Basic during judging)

Plans today: Basic (free) · Builder ($29) · Startup ($79) · Growth · Professional · Enterprise. [docs:pricing]

| Plan | Credits / month | Rate limit | Crypto quotes historical lookback |
|---|---|---|---|
| **Basic** | **15,000** | **50 req/min** | intraday 1 month, **daily 1 year** |
| Builder | 150,000 | 300 req/min | intraday 1 month, daily 3 years |
| Startup | 450,000 | 600 req/min | intraday 1 month, daily from 2010 |

Lookback source: REF `cryptocurrency/quotes-historical` ("Basic (intraday: 1 month, daily: 1 year)"; "Intraday = `5m-12h` intervals, Daily = `1d-1y` intervals"). Credits and rate limits: [docs:pricing]. Older changelog entries give 10 and then 30 req/min for Basic; the current figure is 50. [CL]

**What each claim type needs, and whether Basic can serve it:**

| Claim type | Today (D = today) | Past date D | Basic? |
|---|---|---|---|
| price, mcap, rank | v3 quotes/latest | v3 quotes/historical | ✅ live; past ✅ up to 1 year back |
| change 24h/7d/30d | quotes/latest `percent_change_*` | 2 historical points, computed in code | ✅ (up to 1 year) |
| total_mcap, btc_dominance | global-metrics/quotes/latest | global-metrics/quotes/historical | ✅ (up to 1 year) |
| fear_greed | fear-and-greed/latest | fear-and-greed/historical (paged, no dates) | ✅ |
| altseason (P1) | altcoin-season-index/latest | altcoin-season-index/historical (`timeframe` 7d/30d/90d only) | ✅ for D within 90 days; older → `cant_check` |
| ath (P1) | price-performance-stats/latest | — | ❌ **not on Basic or Builder** [docs:pricing] → `cant_check` (plan) or snapshot |
| rwa_avg_price, rwa_premium (P1) | v5 RWA quotes/latest | v5 RWA quotes/historical (aggregate only) | ✅ [docs:pricing]; history lookback per plan not stated |
| (not used) OHLCV | — | v5 / v2 ohlcv/historical | ❌ not on Basic or Builder [docs:pricing] |

---

## 1. Endpoint reference

### 1.1 Resolve symbol → id: `GET /v1/cryptocurrency/map` [docs] REF `cryptocurrency/cryptocurrency-id-map`
- Params:
  - `listing_status`: default active; `inactive` and `untracked` also allowed.
  - `start`, `limit`.
  - `sort`: `cmc_rank` | `id`.
  - `symbol`: comma-separated. "If this option is passed, other options will be ignored."
  - `aux`: `platform,first_historical_data,last_historical_data,is_active,status`.
- Fields: `id, rank, name, symbol, slug, is_active, status, first_historical_data, last_historical_data, platform{…}`.
- Update frequency: "every 30 seconds". Credits: not stated. Plan: not stated on the page (assumed every plan; confirm in T0.5).
- Symbol collisions: "the API will always default to the cryptocurrency with the highest market cap if there are multiple matches". Prefer ids. [docs] STD

### 1.2 Latest quote: `GET /v3/cryptocurrency/quotes/latest` [docs] REF `cryptocurrency/quotes-latest`
- **Use v3.** The docs list v2 under "Deprecated". [docs] (The v2 page still exists, with a different response shape.)
- Plans: Basic and every tier above.
- Params:
  - one identifier type: `id`, `slug` or `symbol`, comma-separated.
  - `convert` (default USD; Basic allows **1** convert per call [docs:pricing]), `convert_id`.
  - `aux`, `skip_invalid`.
- Cache: "Every 15 to 25 seconds".
- Credits: "1 call credit per 250 cryptocurrencies returned (rounded up)", plus 1 per `convert` beyond the first.
- **Shape (v3):** `data` is an **array**, one item per coin. `quote` is an **array**, one item per convert currency (`{id, symbol, price, …}`), not an object keyed by `USD`. [docs] STD
- Fields used:
  - item: `id, name, symbol, slug, cmc_rank, last_updated`.
  - `quote[]`: `price, volume_24h, percent_change_1h, percent_change_24h, percent_change_7d, percent_change_30d, market_cap, market_cap_dominance, last_updated`.

### 1.3 Historical quote: `GET /v3/cryptocurrency/quotes/historical` [docs] REF `cryptocurrency/quotes-historical`
- Plans and lookback: see §0 (Basic: daily 1 year, intraday 1 month).
- Params:
  - `id` or `symbol` (no `slug`).
  - `time_start`, `time_end`: Unix or ISO; `time_end` inclusive.
  - `count`: default 10, "current query limit is 10000".
  - `interval`: `yearly, monthly, weekly, daily, hourly, 5m … 12h, 24h, 1d, 2d, 3d, 7d, 14d, 15d, 30d, 60d, 90d, 365d`.
  - `convert` ("up to 3"; Basic 1 [docs:pricing]), `convert_id`.
  - `aux`: `price,volume,market_cap,circulating_supply,total_supply,quote_timestamp,is_active,is_fiat,search_interval`.
- **Time convention:**
  - `interval=daily`: "Get the first quote available at the beginning of each calendar day."
  - Generally, "the historic quote that is closest in time to the requested time" is returned.
  - The docs' tip: "Want to get the last quote of each UTC day? Don't use "interval=daily"… Instead use "interval=24h"… pass ex. "time_start=2019-01-04T23:59:00.000Z"".
- ⚠ Contradiction to settle in T0.5: the historical-data guide (`guides/get-historical-price-data.md`) shows `interval=daily` results stamped `23:59:59.999Z`, and shows `data` as an array. [docs]
- Cache: "Every 5 minutes". Credits: "1 call credit per 100 historical data points returned (rounded up)", plus 1 per extra convert.
- Shape: "an object map keyed by the identifiers you sent".
  - By id: `data["1"].quotes[i].quote.USD.price`.
  - By symbol: each value is an **array** of every coin with that symbol, "even when you send one symbol".
  - Point fields: `timestamp`, `quote.USD{price, volume_24h, market_cap, timestamp}`.
  - Doc error: `market_cap` is described as "Number of market pairs". [docs]
- Errors listed: 400/401/403/429/500.

### 1.4 All-time high: `GET /v2/cryptocurrency/price-performance-stats/latest` [docs] REF `cryptocurrency/price-performance-stats`
- **Not on Basic or Builder** (Startup and above). [docs:pricing]
- Params: `id`, `slug`, `symbol`, `time_period` (default `all_time`; also `yesterday,24h,7d,30d,90d,365d`), `convert`, `convert_id`, `skip_invalid`.
- Fields: `data[<id>].periods.all_time.quote.USD.high` is the ATH price, and `.high_timestamp` its date. Also `open/low/close`, `percent_change`, `price_change`.
- Cache: every 60 s. Credits: 1 per 250 coins, plus 1 per extra convert.

### 1.5 Global metrics latest: `GET /v1/global-metrics/quotes/latest` [docs] REF `global-metrics/quotes-latest-3`
- Plans: Basic and above. Params: `convert`, `convert_id`. Cache: "Every 5 minute". Credits: 1 per call, plus 1 per extra convert.
- Fields:
  - `btc_dominance, eth_dominance, btc_dominance_yesterday, last_updated`.
  - `quote.USD{total_market_cap, total_volume_24h, altcoin_market_cap, total_market_cap_yesterday, total_market_cap_yesterday_percentage_change}`.

### 1.6 Global metrics history: `GET /v1/global-metrics/quotes/historical` [docs] REF `global-metrics/quotes-historical-3`
- Lookback: Basic "intraday: 1 month, daily: 1 year". Builder 3 years. Startup and above "from 2013".
- Params, time convention and credits: as §1.3 (`time_start`, `time_end`, `count` ≤ 10000, the same interval enum, 1 credit per 100 points). `aux` includes `btc_dominance`.
- Cache: 5 min.
- Fields: `quotes[]{timestamp, btc_dominance, eth_dominance, quote.USD{total_market_cap, total_volume_24h, altcoin_market_cap, timestamp}}`.

### 1.7 Fear & Greed [docs] REF `global-metrics/cmc-crypto-fear-and-greed-latest` and `-historical`
- `GET /v3/fear-and-greed/latest`:
  - No params. Fields: `data{value, value_classification, update_time}`.
  - Cache every 15 min. 1 credit per request.
- `GET /v3/fear-and-greed/historical`:
  - **Only `start` and `limit` (pagination); there is no `time_start`/`time_end`.** Defaults and maximums are not stated.
  - "Returns a paginated list of all CMC Crypto Fear and Greed values at 12am UTC time."
  - Fields: `data[]{timestamp, value, value_classification}`.
  - "1 API call credit per request no matter query size." Cache every 15 s.
  - → To find day D: fetch one large page (e.g. `limit=400`), cache it for 24 h, and look D up in code.
- Classification bands:

  | Value | Classification |
  |---|---|
  | 1 ≤ x < 20 | Extreme Fear |
  | 20 ≤ x < 40 | Fear |
  | 40 ≤ x < 60 | Neutral |
  | 60 ≤ x < 80 | Greed |
  | 80 ≤ x ≤ 100 | Extreme Greed |

- Plans: every tier, Basic included. [docs:pricing]

### 1.8 Altcoin Season Index [docs] REF `global-metrics/altcoin-season-index-latest` and `-historical`
- `GET /v1/altcoin-season-index/latest`:
  - Fields: `altcoin_index` (0–100), `altcoin_marketcap`, `snapshot_time`, `yearly_high(_date)`, `yearly_low(_date)`.
  - ">75 suggest altcoin season, below 25… Bitcoin season."
- `GET /v1/altcoin-season-index/historical`:
  - **The only param is `timeframe` = `7d|30d|90d`** (default `7d`), so arbitrary dates are not possible.
  - Fields: `data{timeframe, points[]{timestamp, altcoin_index, altcoin_marketcap}}`, oldest first.
- Both: cache 15 min; 1 credit per request; every tier. [docs:pricing]

### 1.9 Real-world assets (v5) [docs] REF `real-world-assets/…`
- `GET /v5/real-world-assets/map`:
  - Params: `asset_type`, `symbol` (overrides other filters), `sort`, `start`, `limit`.
  - Fields: `rwa_assets[]{rwa_id, name, symbol, slug, asset_type, rwa_rank, has_tokens, …}, total_size, has_more`.
  - "No credit is needed". Cache 30 s.
- `GET /v5/real-world-assets/quotes/latest`:
  - Identifier: one of `rwa_id`, `rwa_slug`, `symbol` per request. Also `convert`, `convert_id`.
  - Fields: `rwa_assets[]{rwa_id, symbol, average_tokenized_price, tokenized_market_cap, tokenized_volume_24h, last_updated, tokens[]{crypto_id, symbol, name, issuer_id, issuer_name, price, market_cap, volume_24h}, …}`.
  - Cache 60 s. 1 credit per 250 assets.
- `GET /v5/real-world-assets/quotes/historical` (new 2026-11-18 [CL]):
  - Aggregate per asset only: `quotes[]{timestamp, average_tokenized_price, tokenized_market_cap, tokenized_volume_24h}`.
  - "Each data point is the first value recorded in its period, stamped at the start of the period."
  - Daily points start at 00:00 UTC for commodities, and at midnight New York time for stocks and ETFs.
  - "History starts no earlier than January 1, 2020." The per-plan lookback table is missing from the markdown.
  - Beyond the plan's window: "returns `403` with error code `1014`".
  - 1 credit per 100 points (0 if empty).
- `GET /v5/real-world-assets/info`, `/issuers/list`, `/issuers` (`issuer_id` is 24-hex): 1 credit per request or per 250 assets.
- Market pairs: Growth and above. [docs:pricing] We don't use it.

## 2. Errors [docs] ERR, STD

- Envelope: `{"data":…, "status":{"timestamp","error_code","error_message","elapsed","credit_count","notice"}}`. "A `status` object is always included… when possible."
- `error_code` type: the STD schema allows an integer or a string (e.g. `"0"`), so parse both. [docs] [team:Parallax]
- If no specific code fits, "the HTTP status code for the general error type is returned".
- Codes:

| HTTP | Code | Name | Our handling |
|---|---|---|---|
| 401 | 1001 | API_KEY_INVALID | config error → `cant_check` (plan), alert in /api/status |
| 401 | 1002 | API_KEY_MISSING | same |
| 402 | 1003 | API_KEY_PLAN_REQUIRES_PAYEMENT (sic) | plan error |
| 402 | 1004 | API_KEY_PLAN_PAYMENT_EXPIRED | plan error |
| 403 | 1005 | API_KEY_REQUIRED | plan error |
| **403** | **1006** | **API_KEY_PLAN_NOT_AUTHORIZED** "Your API Key subscription plan doesn't support this endpoint." | **plan error → snapshot, else `cant_check` (plan)** |
| 403 | 1007 | API_KEY_DISABLED | plan error |
| 429 | 1008 | minute rate limit ("Wait 60 seconds") | retry once after the reset, then `cant_check` |
| 429 | 1009 / 1010 | daily / monthly limit | plan error (credits exhausted) |
| 429 | 1011 | IP_RATE_LIMIT_REACHED | as 1008 |
| 403 | 1014 | beyond the plan's lookback window (RWA historical page only) | plan error |

- Auth failures on some newer endpoints come back as HTTP 200 with `error_code` 1001/1002. Always check `status.error_code`. [docs: Chat Completions page]
- Not documented: an example 1006 body, and the exact thresholds for 1009/1010. → T0.5.

## 3. Gotchas reported by other teams (verify in T0.5)
- RWA `tokens[]` mixes units (gold **per gram** next to **per troy ounce**) with no unit field; convert gram → oz (× 31.1035) by heuristic. [team:Parallax][team:Signal Desk]
- RWA `tokens[]` contains null prices, zero-volume tokens and derivative proxies. Exclude them, with a reason. [team:Parallax]
- Duplicate symbols across issuers: key tokens by `crypto_id`. [team:Parallax]
- `assets/list` once returned `rwa_id: null`, which broke a batched quotes call. Filter nulls before batching. [team:Parallax]
- RWA market-pairs gave 403/1006 on Basic. [team:Parallax][team:Signal Desk] This is consistent with the pricing matrix (Growth and above).
- The keyless public API (`/public-api/...`) rate-limits per server IP quickly. Use the keyed Pro API. [team:Signal Desk]

## 4. Open questions for the T0.5 probe (with a Basic key)
- [ ] v3 quotes/historical `interval=daily`: are timestamps at 00:00 (reference) or 23:59:59.999 (guide)? And is `data` a map or an array?
- [ ] v3 quotes/latest: confirm the array shape and the `percent_change_*` field names.
- [ ] Basic: confirm 1006 on price-performance-stats, and capture the body.
- [ ] Basic: request a date 13 months back on quotes/historical. What exactly comes back: a 1006, a 1014, or empty data?
- [ ] fear-and-greed/historical: default and maximum `limit`; how far back the history goes.
- [ ] map: credit cost (read `status.credit_count`).
- [ ] RWA quotes/historical lookback on Basic.
- [ ] Does `status.credit_count` appear on every response? We'll use it for the per-check credit tally.
