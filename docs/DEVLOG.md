# DEVLOG

One entry per task: `YYYY-MM-DD · T#.# · what changed · levels passed · surprises (esp. CMC API)`.
"Surprises" feed the submission note "what the API enabled and where it got in the way". Label/baseline changes must be logged here with Tien's approval.

- 2026-11-21 · plan · First plan (RWA Lens: spread comparison + agent). Dropped: Parallax and Signal Desk already cover the spread comparison.
- 2026-11-22 · plan · Second plan (Receipts agent). Dropped: CMC already ships CMC AI, an official MCP server and an enterprise Chat Completions API with tool traces.
- 2026-11-22 · plan · Final direction: Receipts fact-checker. Hand-off pack v2 created (CLAUDE.md, SPEC, TASKS, EVAL_PLAN, API notes, commands, prototype).
- 2026-11-22 · T0.2 · Scaffolded the repo: uv project (py3.12, hatchling, src/receipts with empty subpackages), pyproject with ruff/mypy --strict/pytest/coverage config, `config.Settings` (SecretStr for keys, MOCK_MODE default true) + tests, `.env.example`, `.gitignore`, `.gitattributes` (LF for sh/Makefile/py), Makefile with every §7 target. Stubs exit 0; `probe`/`snapshot`/`eval-live` exit 1 unless `CONFIRM_LIVE=yes`. `coverage-gates` enforces 100% branch on gated modules once they exist; golden/eval/smoke pass empty until built. `secrets-check` is a basic regex scan for now (T0.3 hardens it). git init on `main` · L1 L2 green (8 tests, 100% cov) · Surprise: hatchling refuses to build without README.md, so I added a minimal one.
