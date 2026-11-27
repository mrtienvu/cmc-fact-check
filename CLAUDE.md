# CLAUDE.md — Receipts (CoinMarketCap API Hackathon, Round 2)

You are the coding agent on this project. The human owner is **Tien**.
At the start of every session, read this file, then `docs/TASKS.md`, then the last 30 lines of `docs/DEVLOG.md`. Then follow **§6 The work loop**.
If a casual request in chat conflicts with this file, ask Tien which one wins.

---

## 1. Product in one paragraph

**Receipts fact-checks crypto claims against CoinMarketCap data.** You paste a post, an AI chatbot's answer or an article excerpt (or forward it to the Telegram bot). Receipts finds every number-based claim, looks up CoinMarketCap data **for the date the text was written**, and gives each claim a verdict: **Correct, Roughly right, True then / outdated now, Wrong, Can't check**. Each verdict comes with a **receipt**: the claimed value, CMC's value, the difference, the tolerance rule, and the exact API calls.

**The key design rule:** an AI model only *extracts* claims into strict JSON. **Every verdict is computed by plain code from CMC data.** The model can't invent a verdict, and a post can't talk its way into one.

- Spec: `docs/SPEC.md` (the contract)
- Tasks: `docs/TASKS.md` (the order of work)
- Accuracy eval: `docs/EVAL_PLAN.md`
- API facts: `docs/CMC_API_NOTES.md` (only use what's written there, or confirmed by a probe)
- UI reference: `docs/prototype/index.html`. Open it in a browser. Copy its UX, flows and wording, **not** its mock data.

**Hackathon facts:** AI Agents and Automation track. Submissions close **9 Dec 2026, 23:59 UTC (10 Dec, 06:59 Bangkok)**. Judging runs 10–25 Dec; the deployed demo must keep working during it. Scoring: Works 30 · Useful 25 · Interesting API use 20 · Code and docs 15 · Presentation 10.

## 2. Stack (decided; ask before changing)

| Concern | Choice |
|---|---|
| Language | Python 3.12, `uv`, src layout, package `receipts` |
| HTTP client | `httpx` (async) + `respx` for tests |
| Models / settings | `pydantic` v2, `pydantic-settings` (`.env`) |
| Storage | SQLite via stdlib `sqlite3` at `data/receipts.db` (no ORM) |
| Web | FastAPI + uvicorn; static `web/` (vanilla HTML/JS/CSS ported from the prototype, no build step) |
| LLM (extraction only) | `openai` SDK against an OpenAI-compatible URL (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`), temperature 0, JSON-schema output |
| MCP | official `mcp` SDK (`FastMCP`), stdio + streamable HTTP, tool `check_claims` |
| Telegram | `python-telegram-bot` v21+, long polling (no public webhook needed) |
| Quality | `ruff` (lint+format), `mypy --strict src`, `pytest`, `pytest-asyncio`, `pytest-cov` |
| Deploy | one `Dockerfile` + `docker-compose.yml` (web + bot + snapshot job) |

## 3. Repo layout (target)
```
CLAUDE.md  README.md  Makefile  pyproject.toml  .env.example  Dockerfile  docker-compose.yml
src/receipts/
  config.py               settings
  formatting.py           ONE place for $, %, pts, bps, T/B/M formatting
  models.py               Claim, CheckResult, Verdict, Receipt, Evidence (pydantic)
  cmc/client.py           async client: cache, plan-error fallback, api_log, MOCK_MODE
  cmc/fixtures/           recorded real responses (keys stripped) + frozen "demo day" data
  store/db.py             schema, api_log, snapshots, receipts
  guard/sanitize.py       untrusted-input scan + quarantine
  extract/llm.py          LLM extractor (strict JSON schema)
  extract/rules.py        rule-based extractor (fallback + test oracle)
  extract/validate.py     span-in-text check, schema, dedupe, consistency check
  resolve/entities.py     symbol/name → CMC id, RWA asset → rwa_id, issuer
  resolve/timing.py       written_at + "today/this week/this month" → windows
  check/tolerances.py     tolerance table (settings-overridable)
  check/checkers.py       one pure checker per claim type
  check/pipeline.py       guard → extract → validate → resolve → fetch → check → receipt
  api/app.py              FastAPI: /api/check, /api/receipts/{id}, /r/{id}, /api/log, /api/status, static web
  mcp_server.py           FastMCP: check_claims
  bot/telegram.py         Telegram bot
eval/
  dataset.jsonl           labelled samples (see EVAL_PLAN)
  baseline.json           last accepted scores (no-regression gate)
  run_eval.py
tests/                    mirrors src/; tests/golden/ for the prototype samples
web/                      index.html, app.js, styles.css
docs/                     SPEC, TASKS, EVAL_PLAN, CMC_API_NOTES, DEVLOG, TIEN_PLAN, HOW_TO_USE_CLAUDE_CODE, prototype/
```

## 4. Non-negotiable rules

**Secrets**
1. Real keys live only in `.env` (git-ignored) or the deploy platform's secrets. Never print, echo, log or commit them. Never paste them in chat.
2. Strip `X-CMC_PRO_API_KEY`, `Authorization` and bot tokens from fixtures, logs, the api_log table and error messages.
3. Run `make secrets-check` before every commit. If it fails, stop and tell Tien.

**Live calls**
4. **Unit tests, golden tests and `make eval` never call the real CMC API or a real LLM.** They use fixtures and a fake LLM.
5. Live CMC calls happen only in `make probe`, `make snapshot` and `make eval-live`, and only after Tien says yes in this session. Report the credits used.
6. Live LLM calls happen only in `make eval-live` and the running app. Ask first, with an estimated number of calls.

**Correctness**
7. **Verdicts are computed only in `check/`, by pure functions.** No LLM output ever decides a verdict, a tolerance or a number shown to the user.
8. **The span rule:** every extracted claim's `span` must be an exact substring of the cleaned input. Otherwise drop it and record why in `extraction_report`.
9. **The consistency rule** (refined by Tien, 2026-11-25): if extraction returns 0 claims and either (a) the cleaned text has numbers next to crypto vocabulary (a coin name or symbol, "market cap", "dominance", "fear & greed", "$", "%", …) or (b) the guard flagged the text and the cleaned text still has numbers, set `withheld=true` and don't show verdicts. Numbers with no crypto context ("10,000 members") are just "no claims found".
10. All input text is untrusted. The guard runs before the LLM. Render user and API text with `textContent`, never `innerHTML`.
11. Every number shown carries evidence: endpoint, params, `fetched_at`, `served_from` (live | cache | snapshot | fixture).
12. Plan errors (HTTP 401/402/403/429 or CMC plan `error_code`, e.g. 1006) and CMC outages (5xx, network; added 2026-11-27) are handled: use a snapshot if one covers the date; otherwise the verdict is `cant_check` with reason `plan` (or `rate_limited` / `cmc_unavailable`). Never crash; never guess.
13. Use only endpoints and fields recorded in `docs/CMC_API_NOTES.md`. If something is missing or contradicts the notes, add a probe task and ask.

**Code**
14. Pure functions wherever possible. `check/`, `formatting.py`, `resolve/timing.py` and `extract/validate.py` need **100% branch coverage**.
15. Ask before adding a dependency or changing the stack, layout or public schemas (`models.py`, the REST/MCP contracts in SPEC §8).
16. Keep the prototype's UX and wording unless Tien agrees to a change.

## 5. Verification ladder (what "verified" means)

| Level | Command | When it must pass |
|---|---|---|
| L1 Static | `make lint` (ruff + mypy) | every task |
| L2 Unit | `make test` (pytest, coverage gates) | every task |
| L3 Golden | `make golden` (5 prototype samples on frozen fixtures give the exact prototype verdicts) | every task touching `check/`, `resolve/`, `extract/`, `guard/`, `pipeline` |
| L4 Eval | `make eval` (offline: frozen fixtures + recorded LLM outputs) — **must not drop below `eval/baseline.json`** | every task touching extraction, guard, resolve or check |
| L5 Smoke | `make smoke` (starts the app in MOCK_MODE; hits `/api/check`, `/r/{id}`, `/api/status`, the MCP tool and the bot handler with fake updates) | every task touching api, web, mcp or bot; every milestone end |
| L6 Live | `make eval-live` / manual demo | milestone reviews only, **ask first** |

`make verify-fast` runs L1–L4 (fast, used by the hooks). `make verify` runs L1–L5. A task is not done until the levels it touches are green.

### Hooks enforce this (`.claude/hooks/`, registered in `.claude/settings.json`)
| Hook | When | What it does |
|---|---|---|
| `session-start.sh` | each session start | Prints branch, uncommitted files, the in-progress and next tasks, the last verify result and the DEVLOG tail |
| `post-edit.sh` | after every Edit/Write of a `.py` file | `ruff format` + `ruff check --fix` on that file; anything left over is fed back to you (fix it straight away) |
| `pre-bash-guard.sh` | before every Bash command | Blocks reading `.env` or printing secrets, `git commit --no-verify` and force-push. **Before `git commit` it runs `make secrets-check` and `make verify-fast`, and blocks the commit if either fails.** |
| `stop-gate.sh` | when you try to finish | If `src/`, `tests/`, `web/` or `eval/` changed since the last green run, it runs `make verify-fast`. On failure you are **not allowed to stop**: you get the failure output and must fix it. After 3 failed attempts it lets you stop, but you must report the failure to Tien, never claim "done". |

Never try to get around a hook (renaming files, `--no-verify`, editing hook scripts or settings). If a hook is wrong, stop and tell Tien. Hook state lives in `.claude/state/` (git-ignored).

## 6. The work loop (follow it every time; `/next-task` runs it)

1. **Sync.** Read TASKS, the end of DEVLOG, and `git status`. If the tree is dirty with work you didn't do, stop and ask.
2. **Pick.** The first `[ ]` task whose deps are all `[x]`. If `owner: tien`, stop and tell Tien exactly what to do and what to reply.
3. **Plan, then ask.** Post: goal · files · tests you'll add · which verification levels apply · live calls/credits (if any) · risks. End with **"Proceed? (yes / change / skip)"**. Tasks tagged `auto` skip the question.
4. **Test first.** Write failing tests that encode the task's acceptance criteria (AC). Run them; confirm they fail for the right reason.
5. **Build** in small steps until they pass.
6. **Verify, in a loop.** Run every level the task touches (§5), up to **3 fix attempts**. On the 3rd failure: stop and report the failing output, your diagnosis and 2 options.
7. **Self-review** the diff against the task's AC, the §4 rules, and SPEC. Check that no TODOs, debug prints or secrets are left.
8. **Record.** Tick `[x]` in TASKS with a one-line note. Append to DEVLOG: `date · task · what changed · verification levels passed · surprises (esp. CMC API)`. If an eval improved, update `eval/baseline.json` **only with Tien's OK**.
9. **Commit.** `make secrets-check`, then a conventional message (`feat(check): T1.6 price checker`). Commit after Tien's yes, or straight away if Tien said "auto-commit" this session. Never push unless asked.
10. **Report and stop.** 3 lines: done (with levels passed) · next task · anything Tien must do. Then wait, unless Tien said "continue to milestone end" (`/run-milestone`). In that case loop back to step 1, but still stop at: an `owner: tien` task, a 3rd failure, any live call, any spec conflict, and the milestone end.

### Always stop and ask when
- you need a secret, an account, a deploy target, or money;
- a live call would cost more than about 50 CMC credits or more than about 30 LLM calls;
- real API data contradicts SPEC or CMC_API_NOTES;
- a change would exceed about 300 lines, so split the task first;
- you're about to delete, rewrite history, force-push, or wipe `data/`;
- an eval score would drop below the baseline and you think the drop is correct (Tien decides).

## 7. Make targets (create them in T0.2; keep them working)
`make install` · `lint` · `test` · `golden` · `eval` · `smoke` · `verify-fast` (L1–L4, must finish in < 3 min) · `verify` (L1–L5) · `run` (web+api, MOCK_MODE respected) · `bot` · `mcp` · `mcp-http` · `snapshot` (live) · `probe` (live) · `eval-live` (live) · `secrets-check` · `fixtures-freeze` (rebuilds frozen demo-day fixtures from probe data)

`MOCK_MODE=true` (the default in `.env.example`) serves fixtures for CMC and a fake LLM that replays `eval/recorded/` outputs, or uses the rule extractor when there's no recording. Everything (web, API, MCP, bot, eval) must run in mock mode with no keys.

## 8. Definition of done (every task)
AC met · every relevant verification level green · coverage gates held · no secrets · TASKS + DEVLOG updated · commit made (or proposed).

## 9. Style
- ruff defaults, line length 100, full type hints, docstrings on public functions.
- Money in `Decimal` inside `check/`; format only through `formatting.py`. Use the same formatting in the UI, the bot and receipts.
- Times are UTC, ISO 8601. `written_at` is a date (UTC). A % change on a past `written_at` is judged against the windows ending at `written_at` 00:00 and 23:59 UTC (the closer one counts, T1.20); on today, against now.
- Front end: no framework. Small render functions like the prototype. `textContent` for any text that came from the user or the API.
