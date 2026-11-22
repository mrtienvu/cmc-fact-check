# CMC API notes

Rule: use only what's in this file. Each line has a source tag:
`[docs]` official docs · `[team:X]` reported in another hackathon team's public write-up (treat as **unverified** until T0.5) · `[probe]` confirmed by our own live probe (T0.5).

Base URL `https://pro-api.coinmarketcap.com`, header `X-CMC_PRO_API_KEY`. Docs index: https://pro.coinmarketcap.com/llms.txt (append `.md` to doc pages for Markdown).

## Endpoints Receipts plans to use

| Purpose | Endpoint | Status |
|---|---|---|
| Resolve symbol → id | `GET /v1/cryptocurrency/map` | [docs] |
| Latest price, % change 24h/7d/30d, market cap, rank | `GET /v2/cryptocurrency/quotes/latest` | [docs] (fields to confirm in T0.4) |
| Historical price at a date | `GET /v3/cryptocurrency/quotes/historical` | [team:Signal Desk] works by `crypto_id`; plan/lookback TBD |
| Historical OHLCV (alternative) | `GET /v2/cryptocurrency/ohlcv/historical` | [docs] daily history depth varies by plan (pricing page) |
| All-time high | `GET /v2/cryptocurrency/price-performance-stats/latest` | [docs] listed; fields TBD |
| Total market cap, BTC dominance | `GET /v1/global-metrics/quotes/latest` | [docs] |
| Global metrics history | `GET /v1/global-metrics/quotes/historical` | TBD in T0.4 |
| Fear & Greed latest | `GET /v3/fear-and-greed/latest` | [docs] / [team:Signal Desk] |
| Fear & Greed history | `GET /v3/fear-and-greed/historical` | [docs] Basic and above; daily values at 12am UTC |
| Altcoin Season | `GET /v1/altcoin-season-index/latest`, `/historical` | [docs] |
| RWA symbol → rwa_id | `GET /v5/real-world-assets/map` | [docs] 0 credits, Basic and above |
| RWA quotes (average_tokenized_price + tokens[]) | `GET /v5/real-world-assets/quotes/latest` | [team:Parallax][team:Signal Desk] one call returns every issuer token |
| RWA aggregate history | `GET /v5/real-world-assets/quotes/historical` | [team:Signal Desk] aggregate only |
| RWA info / issuers | `/v5/real-world-assets/info`, `/issuers/list`, `/issuers` | [docs] |
| RWA market pairs | `/v5/real-world-assets/market-pairs/list` | [team:Parallax][team:Signal Desk] **403 / 1006 on Basic** although docs list Basic. We don't depend on it. |

## Gotchas reported by other teams (verify in T0.5)
- `status.error_code` is the **string** `"0"` in some responses, while the docs show a number. Parse both. [team:Parallax]
- RWA `tokens[]` mixes units (gold **per gram** next to **per troy ounce**) with no unit field; convert gram → oz (× 31.1035) by heuristic. [team:Parallax][team:Signal Desk]
- RWA `tokens[]` contains null prices, zero-volume tokens and derivative proxies. Exclude them, with a reason. [team:Parallax]
- Duplicate symbols across issuers: key tokens by `crypto_id`. [team:Parallax]
- `assets/list` once returned `rwa_id: null`, which broke a batched quotes call. Filter nulls before batching. [team:Parallax]
- `/v1/cryptocurrency/trending/*` needs Startup or above. [team:CMC Research Agent]
- The keyless public API rate-limits per server IP quickly, and its quote shape differs (array vs `quote.USD`). Use the keyed Pro API. [team:Signal Desk]
- Auth failures on some newer endpoints return HTTP 200 with `status.error_code` 1001/1002. Always check `status.error_code`, not only the HTTP status. [docs: Chat Completions page]

## To fill in during T0.4 / T0.5
- [ ] Exact fields for percent_change_24h/7d/30d, cmc_rank, last_updated in quotes/latest v2.
- [ ] Historical quotes: plan availability on Startup vs Basic, max lookback, time convention (close at 23:59:59 vs 00:00), credits per call, interval values.
- [ ] Global-metrics historical: availability and fields (btc_dominance, total_market_cap).
- [ ] Price-performance-stats: ATH fields and time periods.
- [ ] RWA quotes/latest: exact field names (`average_tokenized_price`, `tokens[].price`, `issuer_id`, `crypto_id`, volume), batching limit.
- [ ] The plan-error response for each endpoint we use (HTTP status + error_code + message).
- [ ] Rate limits per minute on Startup and Basic.
