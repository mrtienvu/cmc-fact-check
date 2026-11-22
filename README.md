# Receipts

Fact-check number-based crypto claims against CoinMarketCap data. An AI model only *extracts*
claims; every verdict is computed by plain code from CMC data, with a receipt for each number.

> Work in progress for the CoinMarketCap API Hackathon. The full README for judges comes in T4.2.

## Quick start (mock mode, no keys needed)

```bash
cp .env.example .env     # MOCK_MODE=true by default
make install
make verify              # lint, tests, golden, eval, smoke
```

See `docs/SPEC.md` for the design and `docs/TASKS.md` for progress.
