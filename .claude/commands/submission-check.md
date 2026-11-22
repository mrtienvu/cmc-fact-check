---
description: Check the project against every hackathon submission requirement
disable-model-invocation: true
---
Produce a pass/fail checklist with evidence (file, line, URL or command output):
1. Public repo; no secrets in the tree OR git history (report only that a hit exists and where — never print it).
2. Working demo: deployed URL and Telegram bot respond; MOCK_MODE quick start works from a clean clone (fresh venv, `uv sync`, `make run`).
3. README names EVERY CMC endpoint used (compare with distinct endpoints in api_log and in src/receipts/cmc/).
4. README shows evidence of a real API call (code + stripped response).
5. README has "what the API enabled / where it got in the way".
6. README has eval results (docs/EVAL_RESULTS.md) incl. holdout.
7. Track stated: AI Agents and Automation.
8. Demo video link + X post link (+ #BuildwithCMC) present — ask Tien for URLs if missing.
9. `make verify` green.
End with the exact list of what Tien must still do.
