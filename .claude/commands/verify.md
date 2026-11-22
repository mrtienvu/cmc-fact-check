---
description: Run the full verification ladder L1–L5 and explain failures
disable-model-invocation: true
---
Run `make verify` (lint, test with coverage gates, golden, offline eval vs baseline, smoke in MOCK_MODE).
Print one line per level: PASS/FAIL + a key number (tests passed, coverage of gated modules, eval recall/precision vs baseline, smoke checks passed).
For each FAIL: show the shortest relevant output, your diagnosis, and the smallest fix. Do not fix anything unless Tien says so.
