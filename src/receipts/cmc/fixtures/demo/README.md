# Frozen "demo day" dataset

`dataset.json` is the single source of CMC data for **MOCK_MODE**, the **golden tests** and the
**offline eval**. "Today" is fixed at **2026-11-22**. Rebuild it with `make fixtures-freeze`. The
build is deterministic, and a test fails if the committed file is out of date.

> **The numbers are synthetic.** They are the prototype's mock values (BTC $97,412.50, F&G 38,
> gold average $2,651.80, …), so the 5 prototype samples give the prototype's verdicts. Real BTC
> on 2026-11-22 was about $58K. Never present these numbers as real market data.

## What is real and what is synthetic

| Part | Values | Shape / names |
|---|---|---|
| `latest` (BTC, ETH, SOL, XRP): price, % change 24h/7d, market cap | prototype `COINS` | real v3 quotes/latest `quote[]` field names [probe] |
| `latest.percent_change_30d` | computed from the history, as the prototype does | real |
| `daily` (35 days, 00:00Z) | the last 30 days are the prototype's `HISTORY`: the same seeded generator, verified identical to the prototype's JS. The first 5 days are synthetic (seed 500+i). | real timestamp format `…T00:00:00.000Z` (`interval=daily` = 00:00Z [probe]) |
| `daily[].market_cap` | price × (today's market cap / today's price) | real field name |
| `hourly` (30 days × 24, before today) | synthetic: a straight line between consecutive daily values ±0.3% (seed 700+i). The 00:00 point equals the daily value. Used for SPEC §5 rule A (the day's range). | real timestamp format |
| `map` | the 4 coins use the prototype's ids (they match CMC's well-known ids; BTC = 1 confirmed [probe]) | plus **one real decoy**, "Bitcoin Base" (id 38552, rank 3161), from the probe's `symbol=BTC` result |
| `fear_greed` | the last 30 days are the prototype's `FNG_HIST`; the 5 earlier days are synthetic | real: newest first, **Unix-seconds string** timestamps, labels with the live casing ("Extreme fear") [probe] |
| `global` | today: prototype `GLOBAL` (3.12T, 58.20%); earlier days are a synthetic ramp | real field names |
| `altseason` | fully synthetic (no prototype data) | real field names / ISO-without-ms timestamps [probe] |
| `rwa` | prototype GOLD and NVDA averages and issuer tokens (Issuers F/G/H, A/C/E) | real field names. **GOLD's `rwa_id` is the real 1** [probe] (the prototype used 11). NVDA's `rwa_id` 2, the token `crypto_id`s and the `issuer_id`s are synthetic. **`chain` is not a CMC field**: the prototype needs it for "Issuer H's token on Polygon" |

## Not in this dataset (on purpose)
- **Per-gram gold tokens and zero-volume derivative proxies.** The real API returns both (see the probe's `rwa_quotes_latest.json`). Unit-hygiene tests should use the probe fixture, not this demo set.
- **ATH data.** `price-performance-stats` is blocked on Basic (1006), so ATH is always `cant_check` (reason `plan`), and the demo needs no ATH data.
