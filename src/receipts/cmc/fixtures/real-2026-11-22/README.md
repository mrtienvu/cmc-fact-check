# Real CMC data, frozen 2026-11-22

`dataset.json` holds **real CoinMarketCap data** fetched with a **Basic** key on 2026-11-22. The
real eval samples (`origin: real`, `fixture: real-2026-11-22`) are judged against it.

It was built with `CONFIRM_LIVE=yes make fixtures-freeze-real` (57 credits), then
`make fixtures-freeze-real-daily` (7 credits): **64 credits in total, 28 calls, 0 errors**. Every call is
logged in `meta.calls`. The key is redacted, and secrets-check is clean.

It uses the same compact format as `../demo/dataset.json`:

| Part | Coverage |
|---|---|
| `latest` | BTC 1, ETH 1027, SOL 5426, XRP 52, PAXG 4705, XAUt 5176 (v3 quotes/latest) |
| `daily` | 45 daily 00:00Z points, 2026-10-09 → 2026-11-22 |
| `hourly` | 696 hourly points, 2026-10-24T01:00Z → 2026-11-22T00:00Z (`time_start` is exclusive, so 24 Oct 00:00 is missing) |
| `global` | latest + 45 daily points (BTC dominance, total market cap) |
| `fear_greed` | latest + 40 daily values (newest first, Unix-seconds strings) |
| `altseason` | latest + `timeframe=30d` points |
| `rwa` | GOLD (`rwa_id` 1) latest with all 7 real tokens (including per-gram tokens and a derivative proxy) + 45 daily averages |

Do not edit it by hand. If it is rebuilt on another day, it goes into a new `real-<date>/` folder, and the
samples that use it must be re-labelled with Tien's OK.
