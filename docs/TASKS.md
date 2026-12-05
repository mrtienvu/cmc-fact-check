# Receipts — Task board

Legend: `[ ]` todo · `[~]` in progress · `[x]` done · `[!]` blocked (say why)
`owner: claude` → Claude Code runs it in the work loop (CLAUDE.md §6) · `owner: tien` → a human step; Claude stops and explains.
`auto` → no "Proceed?" question (checks still run; still stops on failure) · `live` → needs Tien's yes for real API/LLM calls.
**V:** the verification levels that must be green to close the task (CLAUDE.md §5: L1 lint, L2 unit, L3 golden, L4 eval, L5 smoke, L6 live).

---

## M0 · Setup, API truth, eval data — Sun 22 → Mon 23 Nov

- [x] **T0.1** Accounts: CMC API key, DoraHacks registration with the same email, Startup tier visible; ask the "keys during judging?" question in the DoraHacks Q&A · owner: tien
  - AC: key in `.env` (pasted by Tien, never in chat).
  - Done 2026-11-22: key loads (verified without printing); CMC_PLAN=basic; DoraHacks answer: keys are **Basic during judging**.
- [x] **T0.2** Scaffold the repo · owner: claude · auto · V: L1 L2 — done 2026-11-22: uv/src layout, all Make targets (live ones gated by CONFIRM_LIVE=yes), Settings, basic secrets-check
  - AC: uv project, src layout `receipts`, every Make target from CLAUDE.md §7 (stubs allowed but exit 0, except the live ones, which print "ask Tien first"), `.gitignore` (`.env`, `data/`, `.venv`, `eval/results/`), `.env.example` with every setting (MOCK_MODE=true), ruff/mypy/pytest/coverage config, `make verify-fast` (L1–L4) and `make verify` (L1–L5) exist (L3–L5 may be empty-pass for now), `.gitattributes` keeps `*.sh` and Makefile as LF, git init + first commit.
- [x] **T0.2b** Prove the hooks work · owner: claude · deps: T0.2 · V: L1 L2 — done 2026-11-22: all 4 hooks fired as designed (details + quirks in DEVLOG)
  - AC: in a scratch branch, show each one firing: (1) an edit leaving a ruff error gets reported; (2) `cat .env` is blocked; (3) a deliberately failing test blocks `git commit`; (4) the Stop hook blocks finishing while that test fails, then allows it once fixed. Revert the scratch branch; record the results in DEVLOG. If a hook doesn't fire, stop and tell Tien (check with `/hooks`).
- [x] **T0.3** Secret scanning · owner: claude · auto · V: L1 L2 — done 2026-11-22: `receipts/secrets_scan.py` (patterns + exact configured values), temp-repo tests, versioned `.githooks/pre-commit`
  - AC: `make secrets-check` catches CMC-key-like strings, `sk-`, Telegram bot tokens (`\d{8,10}:[A-Za-z0-9_-]{35}`), `Bearer `; a test plants a fake key in a temp repo and proves detection; pre-commit hook installed.
- [x] **T0.4** Write `docs/CMC_API_NOTES.md` from the official docs · owner: claude · V: L1 — done 2026-11-22: Basic-first matrix, v3 quotes, error table, open questions for T0.5; 2 SPEC conflicts raised (credits budget, ATH on Basic)
  - AC: for every endpoint in SPEC §6 and §9: path, params, identifier rules, plan availability (Basic vs Startup), credits, update/caching frequency, historical granularity and time convention, max lookback per plan, response fields used, plan-error shape. Sources linked. Facts reported by other teams marked "unverified" until T0.5.
- [x] **T0.5** Live probe · owner: claude · live · deps: T0.1 T0.4 · V: L1 L2 — done 2026-11-22: 15 calls, 11 credits (Basic); results in CMC_API_NOTES §5; price-on-date convention needs Tien's decision
  - AC: `make probe` makes one call per endpoint (with the smallest params), saves stripped responses to `cmc/fixtures/probe/`, prints credits used; CMC_API_NOTES updated with confirmed / contradicted facts (e.g. whether historical quotes work on Startup and Basic; how far back).
- [x] **T0.6** Freeze demo-day fixtures · owner: claude · deps: T0.5 · V: L1 L2 — done 2026-11-22: `cmc/freeze.py` → `fixtures/demo/dataset.json` (prototype values in real CMC shapes; hourly points for rule A) + README
  - AC: `make fixtures-freeze` builds `cmc/fixtures/demo/` (one consistent "today" + 35 days of daily history for the tracked symbols, F&G history, global metrics, RWA demo assets) from probe data plus documented synthetic fill-ins; a README in that folder explains what's real and what's filled in.
- [x] **T0.7** Eval schema + 25 synthetic + 10 injection samples + the 5 prototype samples · owner: claude · deps: T0.6 · V: L1 — done 2026-11-22: 40 samples, 15 holdout, labels with arithmetic in `notes` (proposed; Tien to review)
  - AC: `eval/dataset.jsonl` valid against `eval/schema.json`; 15 samples tagged holdout; a validation test passes.
- [x] **T0.8** Collect 25 real samples into `eval/inbox.md` (text, date, source type, link) · owner: tien · deps: —
  - AC: at least 10 X posts, 5 chatbot answers (include CMC AI), 5 Telegram/news, 5 of your choice.
  - 2026-11-22: 25 in (18 article, 4 telegram, 3 ai_answer).
  - Done 2026-11-26: 40 in (18 article, 8 ai_answer, 4 telegram, 10 tweet). #19 and #38–#40 wording still to confirm from the pages.
- [x] **T0.9** Label the real samples (Claude proposes, Tien confirms) · owner: claude · deps: T0.7 T0.8
  - 2026-11-22: 25 real samples labelled as **proposals** against real frozen CMC data (`fixtures/real-2026-11-22`); waiting for Tien's confirmation + the missing tweets/chatbot answers.
  - 2026-11-26: #26–#40 labelled as proposals (r-026..r-040 in the dataset, 79 samples). **#37 held back**: written 26 Nov, after the 22 Nov freeze, and its total-market-cap level needs data from that day (a re-freeze needs Tien's yes). Waiting for Tien's confirmation of r-001..r-040.
  - 2026-11-26: #37 added as r-037 (holdout) against a new global-only freeze `real-2026-11-26` (2 live credits, Tien: "choose the best option"). 80 samples.
  - AC: 60 samples total, each with a confirmed label; label decisions logged in DEVLOG.
  - Done 2026-11-27 (Tien: "help me do this, follow your recommendation"): 80 samples. Wording of #19, #38–#40 verified verbatim in the raw HTML; all 61 real-sample labels independently re-derived from SPEC + raw fixture data by a separate stdlib script that doesn't use the checker code: 61/61 agree.

## M1 · Deterministic core (no AI) — by Fri 27 Nov

- [x] **T1.1** `formatting.py` · owner: claude · auto · V: L1 L2 (100% branch)
  - AC: $ (2 dp; 4 dp under $10), T/B/M, signed %, signed pts, signed bps, dates; the U+2212 minus; round-trip parse helpers for tests.
  - Done 2026-11-22: prototype formatters ported + index/rank; 47 tests, 100% branch.
- [x] **T1.2** `models.py` per SPEC §3 · owner: claude · auto · V: L1 L2 — done 2026-11-22: + GuardReport/ExtractionReport defined (pending Tien OK), invariants as validators
- [x] **T1.3** CMC client: async, TTL cache, api_log (key stripped), plan-error → typed `PlanError`, MOCK_MODE from `fixtures/demo` · owner: claude · deps: T0.6 T1.2 · V: L1 L2
  - AC: respx tests for 200, the 1006 plan error, 429 retry-after, a network error; a test asserts the key never appears in the log rows.
  - Done 2026-11-22 (split T1.3a client / T1.3b fixtures): `cmc/client.py` + `cmc/fixtures_source.py`; `build_client()`; `CMC_FIXTURE_SET` (demo | real-2026-11-22).
- [x] **T1.4** Store: schema (api_log, snapshots, receipts), idempotent migrations · owner: claude · deps: T0.2 · V: L1 L2 — done 2026-11-22: `store/db.py`, numbered migrations, key-stripping api_log, nearest-snapshot lookup
- [x] **T1.5** `resolve/entities.py` + `resolve/timing.py` · owner: claude · deps: T1.3 · V: L1 L2 (timing 100% branch)
  - AC: symbol/name/alias → id (BTC, "bitcoin", "Bitcoin"); ambiguous symbols resolved by rank with a note; windows for today/past; `as_of` override.
  - Done 2026-11-22: rule-A query plans (hourly ≤30 d, D/D+1 daily ≤365 d, beyond_lookback, future), change plans, window phrases; alias table + 0-credit map lookups; timing 100% branch.
- [x] **T1.6** Checkers P0: price, change, mcap, total_mcap, btc_dominance, fear_greed, forecast · owner: claude · deps: T1.1 T1.5 · V: L1 L2 (100% branch) L3
  - AC: SPEC §5–§6 exactly, including outdated, wrong direction, approx, and plan → cant_check; `rule` text generated from the tolerance table.
  - Done 2026-11-22 (T1.6a tolerances + T1.6b pure checkers): 97/97 labelled P0 claims (synthetic + real) reproduced by the checkers; the formal L3 golden suite arrives with the pipeline (T1.9).
- [x] **T1.7** Guard `sanitize()` · owner: claude · deps: T1.2 · V: L1 L2
  - AC: rules from the prototype plus tests for each; clean texts aren't flagged (≥ 15 negative cases); returns cleaned_text + report.
  - Done 2026-11-22: 4 prototype + 4 hardening rules; all 11 eval injection samples quarantine exactly the labelled sentences; 54 clean eval samples + 16 near-miss texts unflagged.
- [x] **T1.8** Rule extractor (port and harden the prototype's `extract()`) + `validate.py` (span rule, sanity, dedupe, consistency rule) · owner: claude · deps: T1.2 · V: L1 L2 (validate 100% branch) — done 2026-11-25 (T1.8a validate + T1.8b rules): scratch scorer dev recall/precision 1.00/1.00 (tuned on dev), holdout 0.97/1.00 (not tuned); official numbers come from T1.10
- [x] **T1.8c** Harden the rule extractor on the new real dev failures (T1.10 baseline v1) · owner: claude · deps: T1.10 · V: L1 L2 L3 L4
  - Done 2026-11-26: volume / liquidations / flows, drawdowns "from its/their … high|peak", moves to a level ("crashing to", "a drop to … $A–$B") → `other`; "percent" as %. Dev 1.00 on recall/precision/field; baseline v2 (Tien's OK).
  - 2026-11-26 (Tien: option a): sentence splitter no longer breaks after abbreviations ("Nov. 4", "vs.", "U.S."); "from its … high to $Y" → `other`; r-039 moved holdout → dev (24 holdout left).
- [x] **T1.9** Pipeline + golden tests: the 5 prototype samples give exactly the prototype's verdicts on demo fixtures · owner: claude · deps: T1.6 T1.7 T1.8 · V: L1 L2 L3
  - Done 2026-11-25: pipeline + golden suite; **all 5 prototype samples exact** (verdicts + headlines). The RWA checkers (rwa_avg_price, rwa_premium with gram→oz hygiene) were pulled forward from T2.4 with Tien's OK.
- [x] **T1.10** Eval runner (`make eval`, offline) + first baseline with the rules extractor · owner: claude · deps: T0.9 T1.9 · V: L1 L2 L3 L4
  - AC: metrics per EVAL_PLAN §1; Markdown summary; baseline written **after Tien approves**.
  - 2026-11-25: runner + scoring built (`make eval`); first run: recall 0.99, precision 1.00, verdicts 0.97, injection safety 1.00. 
  - Done 2026-11-26 (Tien: write the baseline now): `eval/baseline.json` v1 on 79 samples, rules extractor: recall 0.93, precision 0.97, field 0.96, verdicts 0.97, withheld 0.97, injection safety 1.00, hallucinated spans 0. Re-baseline (with Tien's OK) after the labels are confirmed and when checkers/extractor improve.
- [x] **T1.11** Snapshot job + `make snapshot` (live) + fallback use in checkers · owner: claude · deps: T1.3 T1.4 · V: L1 L2
  - 2026-11-26 (split: >300 lines): **T1.11a** job + `make snapshot` done (≈4 credits/run); **T1.11b** fallback in the fetch step done (plan error → that day's snapshots, else cant_check plan).
- [x] **T1.12** Start the snapshot job running on your machine or server (keep it running until judging ends) · owner: tien · deps: T1.11
  - Done 2026-11-26: live job running since 14:37 UTC (`MOCK_MODE=false CONFIRM_LIVE=yes make snapshot`): 50 coins + global + F&G + 3 RWA (GOLD, SILVER, NVDA) per run, 4 credits, hourly.
- [x] **T1.14** (review B1, blocker) Date parsing: only real month words/abbreviations are dates · owner: claude · deps: — · V: L1 L2 L3 L4
  - AC: "declined 4%", "markets 3%", "decreased 2%", "Marching", "Decentraland" give no `as_of`; "Nov. 4", "4 Dec", "December 4, 2026", "Sept 3" still do.
  - Done 2026-11-26: one shared `MONTH` pattern (full names or exact abbreviations at a word boundary; "May" only capitalised) used by DATE_MD, DATE_DM and FUTURE ("by market close" is no longer a forecast).
- [x] **T1.15** (review B2, blocker) Never crash on CMC values or shapes · owner: claude · deps: — · V: L1 L2 L3 L4
  - AC: zero/negative actual values → `cant_check` (no_data) instead of an exception; malformed shapes (dict `data`, missing `timestamp`, missing fields) → no_data; one claim's failure never fails the receipt (per-claim isolation in the pipeline); a test feeds random malformed CMC responses to every claim type and gets a Receipt each time; snapshot job never raises on malformed items.
  - Done 2026-11-26: 4 layers (fetch MALFORMED → no_data; checkers `usable()` drops non-positive values; pipeline per-claim isolation; snapshot job reports malformed parts). `tests/check/test_robustness.py`: 14 malformed bodies × 9 claim types × 3 days.
- [x] **T1.16** (review S2, S13) RWA historical `time_start` is inclusive; record both conventions in CMC_API_NOTES; the mock matches · owner: claude · deps: — · V: L1 L2 L4
  - Done 2026-11-26: RWA asks from D 00:00 (`daily_value_plan(inclusive=True)`), the mock's RWA history includes `time_start`, CMC_API_NOTES §1.3 and RWA section record both conventions.
- [x] **T1.17** (review S4, S5, S12) Honest reasons: retry once after the rate-limit reset (CMC_API_NOTES §2); new cant_check reasons `rate_limited` and `cmc_unavailable` (schema change, Tien OK 2026-11-26); rank/altseason get their own "not checked yet" text until T2.4 · owner: claude · deps: — · V: L1 L2 L3 L4
  - Done 2026-11-26: `RateLimited(PlanError)` and `CmcDown(CmcUnavailable)` in the client; reasons `rate_limited` / `cmc_unavailable` in models + SPEC §3; retry policy recorded in CMC_API_NOTES.
- [x] **T1.18** (review S6, S10, E3) Snapshot fallback hardening: find coin snapshots without a live map call (symbol stored in the snapshot); writer↔reader contract test; pipeline-level fallback test; cache-hit evidence points at the original call; snapshot job bypasses the cache · owner: claude · deps: — · V: L1 L2
  - Done 2026-11-26: `db.snapshot_subject_by_symbol`, `CmcClient.get(fresh=)`, cache keeps the original Evidence; `tests/check/test_snapshot_contract.py` (job → fallback for 7 types; pipeline with every endpoint blocked).
- [x] **T1.19** (review S7, S8, nits) Guard "rate … true" false positive; sub-cent prices (significant digits); change verbs "decreased/increased"; claimed 0% isn't "down"; F&G lookback; no credit spent for future/beyond-lookback dates; golden pins tolerances; boundary + in/outflow tests; remove dead code · owner: claude · deps: — · V: L1 L2 L3 L4
  - Done 2026-11-26. Not removed: `db.nearest_snapshot` (store API used by tests, likely /api/status) and `timing.window_end` (used by T1.20). The resolver's "BTC matches N coins" note is still not shown: belongs to the receipt UI (T2.5).
- [x] **T1.20** (review S1, S3, D1) Timing decisions (Claude's choice, Tien "follow your choices" 2026-11-26; Tien may override): a 24h/"today" change written on past day D is the 24h ending at D 23:59 (CLAUDE.md §9), not D−1 00:00 → D 00:00; `written_at` up to 1 day ahead of today is treated as today with a note, further ahead → invalid input; SPEC §5: beyond lookback → `plan` (as built) · owner: claude · deps: — · V: L1 L2 L3 L4
  - Done 2026-11-26 with Tien's option (a) instead of "ends at D 23:59" (that made 3 good real verdicts wrong): a past change is judged against the windows ending at D 00:00 and D+1 00:00, the closer one counts, both shown. 3 labels relabelled roughly_right → correct (r-003#1, r-019#0, r-023#2, Tien OK). `Receipt.notes` added. SPEC §3/§5 and CLAUDE.md §9 updated.
- [x] **T1.21** (review E1, E2) Eval hygiene: re-baseline after r-037 once T0.9 labels are confirmed (Tien OK); README caveat that real-sample verdict labels are proposals made with the checker · owner: claude · deps: T0.9 · V: L4
  - Done 2026-11-27: baseline v4 (80 samples). The caveat became a provenance note in EVAL_PLAN §5 (labels proposed with the checker, then independently re-derived, 61/61); the README eval section comes with T4.1.
- [x] **T1.22** SPEC clarifications from the independent labeller (docs, plus one code check) · owner: claude · deps: — · V: L1 L2
  - Write down what the code does: past total market cap / dominance use D and D+1 00:00, closest; "closest" change window = smallest difference (even if the other window has the right direction); bands are inclusive (≤); `approx` widens only price. Check: a past `mcap` claim within 30 days uses hourly points, but hourly quotes may lack `market_cap` (fixture has price only) → fall back to daily for mcap.
  - ✔ 2026-11-27: bug confirmed (frozen hourly points are price-only → past mcap within 30 days was `no_data`); fetch now falls back to the daily D/D+1 points; SPEC §5–6 clarified.
- [x] **T1.13** Milestone review M1 (`/review M1`) · owner: tien · ✔ 2026-11-27 Tien: "M1 approved" (make verify GREEN, eval = baseline v4)
  - AC: `make verify` green on Tien's machine; eval baseline numbers seen and approved.

## M2 · AI extraction + interfaces — by Tue 1 Dec

- [x] **T2.1** LLM extractor with JSON schema, the prompt from SPEC §7, retry once, fallback to rules · owner: claude · deps: T1.8 · V: L1 L2 L3 L4
  - From the M1 review (S11): async extractor in the pipeline; LLM→rules fallback recorded in `ExtractionReport` (model, fallback_reason); validation checks that `value` matches the number in its span.
  - AC: fake-LLM tests: valid output; invalid JSON → retry → rules fallback; an injection inside `<post>` doesn't change output; spans that aren't in the text get dropped.
  - Split (300-line rule): [x] **T2.1a** `extract/llm.py`: prompt, strict schema, retry once, rules fallback, `OpenAIChat`, `RecordedChat` + `record()` (2026-11-27). [x] **T2.1b** (2026-11-27) async extractor in the pipeline, `ExtractionReport.model/fallback_reason`, build the extractor from settings (MOCK_MODE → recorded), value-matches-span check, eval uses it.
- [x] **T2.2** Choose the LLM provider/model for dev and the public demo; put the key in `.env` and set a spend limit · owner: tien
  - 2026-11-27 Tien: LLM credentials are in `.env` (not read by Claude; the spend limit isn't confirmed yet).
- [x] **T2.3** `make eval-live` round 1 (≈60 calls) + prompt fixes until targets are met; record outputs · owner: claude · live · deps: T2.1 T2.2 · V: L4 L6
  - AC: recall ≥ 0.90, precision ≥ 0.90 on the non-holdout split; new baseline approved by Tien.
  - 2026-11-27 round 1: 64 live calls (dev), model `nvidia/nemotron-3.5-lightning-30b-a3b`. Raw: recall 0.72 / precision 0.74. With the deterministic `validate.reshape()` (built from these dev failures) the same outputs replay to recall 0.92 / precision 0.96 → AC met on dev. Recordings in `eval/recorded-candidate/` (not replayed by `make eval`). Holdout (Tien OK, 28 live calls, never tuned on): **recall 0.976, precision 0.952, verdicts 1.00 → MET**. Adopted with Tien's OK: recordings in `eval/recorded/<model>/`, **baseline v6** (extractor llm).
- [x] **T2.4** P1 claim types: rank, ath, altseason, rwa_avg_price, rwa_premium (with gram→oz unit hygiene) · owner: claude · deps: T1.6 · V: L1 L2 L3 L4
  - 2026-11-25: rwa_avg_price and rwa_premium done early in T1.9. Left: rank, altseason (ath stays cant_check: plan).
  - AC: add ≥ 10 eval samples for them; no regression on P0 metrics.
  - Split: [x] **T2.4a** (2026-11-27) rank + altseason fetch and checkers (past rank only from snapshots; Tien OK 2026-11-27). [x] **T2.4b** (2026-11-27) 12 eval samples s-026–s-037 (labels checked by hand from the demo fixtures; for Tien to review). Baseline v5 written (Tien OK).
- [x] **T2.5** REST API + persistence of receipts + `/r/{id}` minimal HTML · owner: claude · deps: T1.9 · V: L1 L2 L5
  - Split (300-line rule): [x] **T2.5a** (2026-11-27) JSON API: `/api/check` (422 / 429 per IP), `/api/receipts/{id}` (404), `/api/log`, `/api/status`, `/api/samples`. [x] **T2.5b** (2026-11-27) `/r/{id}` HTML receipt page, real `make smoke` (L5), `make run`.
- [x] **T2.6** MCP server `check_claims` (stdio + HTTP) · owner: claude · deps: T2.5 · V: L1 L2 L5
  - AC: works in the MCP Inspector; README snippets for LibreChat and Claude Desktop.
  - Split: [x] **T2.6a** (2026-11-27) `mcp_server.py` tool `check_claims` + stdio (`make mcp`, `receipts-mcp`). [x] **T2.6b** (2026-11-27) streamable HTTP at `/mcp` on the web app (host check for the deploy URL), smoke covers stdio + HTTP, README snippets.
  - Left for Tien (AC): open it in the MCP Inspector (`npx @modelcontextprotocol/inspector uv run receipts-mcp`). Open: `/mcp` has no rate limit (REST has 20/min per IP); proposed as a global daily check cap in M3 to protect CMC credits during judging.
- [x] **T2.7** Create the Telegram bot with BotFather; token into `.env` · owner: tien — Tien, 2026-11-27
- [x] **T2.8** Telegram bot (long polling) per SPEC §8 · owner: claude · deps: T2.5 T2.7 · V: L1 L2 L5 — `receipts/bot/telegram.py`, `make bot`; 18 handler tests + smoke; **Tien's manual test pending** (2026-11-27)
  - AC: handler tests with fake updates (text, forwarded with a date, `/check` in a group, too long, rate limited); manual test by Tien.
- [x] **T2.10** Startup plan until 10 Dec (Tien, 2026-11-28: "do 1 + 2, run the probe"): (a) detect the plan from `/v1/key/info`; (b) real ATH checks via price-performance-stats, degrading to "Can't check (plan)" on Basic · owner: claude · V: L1–L5
  - (a) done 2026-11-28: `CmcClient.plan()`, status badge + receipts. Probe: 2 calls, 1 credit.
  - (b) done 2026-11-28: ATH fetch + `check_ath`; rules table, SPEC §5, README updated. Eval/golden stay on Basic (unchanged).
  - (c) done 2026-11-28 (Tien: "yes, add the ATH snapshots"): the snapshot job saves `ath` while on Startup; on Basic, ATH claims use the newest one + the price now. **Needs the live snapshot job running before 10 Dec 03:22 UTC.**
- [x] **T2.11** Startup harvest before 10 Dec 03:22 UTC (Tien, 2026-11-28: "create a script to run snapshot before the Startup plan expires; recalculate the max credits per day"; same key → Basic after) · owner: claude · V: L1 L2
  - (a) done 2026-11-28: `receipts/harvest.py` `plan` (budget, no calls) + `ath` (top 1,000 ATH sweep hourly until the expiry or Basic); `make harvest-plan`, `make harvest`.
  - (b) done 2026-11-28: `harvest history` (top 50 coins + global metrics, April 2013 → 1 Jan 2026, saved as `coin` / `global` snapshots; skips done coins; credit ceiling 3,000). **Tien: run both live before 30 Nov** (November's credits).
- [x] **T2.12** Code-review fixes (Tien, 2026-11-28: "yes" to fixing review findings 1–7 + the limiter part of 8) · owner: claude · V: L1–L5
  - [x] (a) `/mcp` `check_claims` shares the per-IP rate limit; X-Forwarded-For trusted only from private addresses; idle limiter keys pruned
  - [x] (b) Basic-window edges (#4), duplicate-span clause (#5), year rollover (#3), shared-ticker note (#7)
  - [x] (c) Telegram reply under 4096 characters (#6)
- [x] **T2.13** Check that callers of /api/check and /mcp are allowed (Tien, 2026-11-29: "the api calls without apikey, it's not good in security"; plan approved: UI open with a signed session, REST + MCP keyed, hashed keys in `.env`) · owner: claude · V: L1 L2 L5
  - ✔ 2026-11-29: `receipts/auth.py`, `REQUIRE_API_KEY` / `API_KEYS` / `SESSION_SECRET`, `GET /api/session`, `/mcp` 401 without a key, per-key rate limit, `make api-key`. **Tien:** create keys and set the three variables on the host (DEPLOY 3b).
- [x] **T2.14** reCAPTCHA v3 on the web UI's checks (Tien, 2026-11-29: "prevent spam check claims by using Google recaptcha"; plan approved: v3 invisible, fail open if Google is unreachable) · owner: claude · V: L1 L2 L5
- [x] **T2.14c** reCAPTCHA review fixes (Tien, 2026-11-29: "yes" to the /code-review fix plan): refusals logged with the reason + Google's answer; a missing token is refused before the rate limiter; a non-JSON answer at any status fails open (logged with the status); the UI doesn't send a check without a token and says why; one cleared timer per wait; docs: reCAPTCHA needs REQUIRE_API_KEY=true to cover /mcp · owner: claude · V: L1 L2 L5
- [x] **T2.14d** Security-review follow-ups (Tien, 2026-11-29: "do items 2, 3 and 4"): a 4xx siteverify answer that isn't JSON is refused (`bad_answer`) instead of failing open (overrides the T2.14c rule); UI session timestamps must be ASCII digits; DEPLOY 3b says the session cookie stops sites, not scripts, so the web path needs reCAPTCHA too · owner: claude · V: L1–L5
  - ✔ 2026-11-29: `receipts/captcha.py` (100% branch gate), `RECAPTCHA_SITE_KEY` / `RECAPTCHA_SECRET_KEY` / `RECAPTCHA_MIN_SCORE`, header `X-Recaptcha-Token`, 403 for unkeyed checks without a good token, `/api/status.recaptcha_site_key`, CSP allows Google only when on.
- [x] **T2.14e** CSP `connect-src` for reCAPTCHA (Tien, 2026-11-30: "yes, fix the CSP and commit"; found in the live check: the CSP blocked reCAPTCHA's fetch of `www.google.com/recaptcha/api2/clr`) · owner: claude · V: L1 L2 L5
- [x] **T2.14b** Create the reCAPTCHA v3 keys (domains `factcheck.appvibekit.com`, `localhost`) and set both on the host, then `docker compose up -d web` (DEPLOY 3c) · owner: tien · deps: T2.14 — live 2026-12-03: `/api/status` has the site key; a headless browser gets 403, Tien's browser passes
- [x] **T2.15** LLM retry + fallback to a second provider (Tien, 2026-11-29: "retry and fallback to second llm provider if the first llm failed"; plan approved, second provider is OpenAI-compatible with json_schema) · owner: claude · deps: T2.1
  - ✔ 2026-11-29: bounded `LLM_TIMEOUT_S`/`LLM_MAX_RETRIES` on the SDK; primary → `LLM_FALLBACK_*` provider → rules; receipt's `model` names the one that answered; no schema change. L1–L5 green.
- [x] **T2.15b** Put `LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_MODEL` in the local `.env` and on the host, then `docker compose up -d web bot` (DEPLOY step 3 table) · owner: tien · deps: T2.15 — Tien, 2026-12-03: set on the host
- [x] **T2.16** `MCP_ALLOWED_HOSTS`: extra Host values for `/mcp`, so LibreChat in another Docker container can reach a local Receipts (Tien, 2026-12-05: "B"; plan approved) · owner: claude · V: L1 L2 L5
  - ✔ 2026-12-05: empty by default (same as before: localhost + BASE_URL host, else 421); entries `host[:port|:*]`, bare `*`, schemes and paths refused; their http/https origins allowed too. Tests: default 421, listed hosts 200, others 421, validator. `.env.example`, DEPLOY, SPEC §8.
- [x] **T2.9** Milestone review M2 · owner: tien
  - AC: real check from the web API, MCP (LibreChat) and Telegram; eval numbers approved.
  - ✔ 2026-12-05 (Tien: "T2.9 OK, eval (a)"): web (public, `r_imfvfNjU`), Telegram (T3.7), MCP from LibreChat (local stack, live CMC, `r_xe_F7ZMC`); eval numbers in `docs/EVAL_RESULTS.md` accepted as they are (recorded `nemotron` replies; no live re-run on `openrouter/free`).

## M3 · Web UI, deploy, polish — by Sat 5 Dec (feature freeze)

- [x] **T3.1** Port the prototype "Check a post" view onto the real API · owner: claude · deps: T2.5 · V: L1 L2 L5
  - AC: the same layout and wording; samples from `/api/samples`; highlights by span; claim cards with evidence; reply + copy; textContent only; usable at 390 px.
  - ✔ 2026-11-27: `web/` (index.html, app.js, lib.js, styles.css) at `/`; checked in headless Chromium at 1280 px and 390 px (no console/CSP errors, no horizontal scroll). Other tabs say "Coming soon" until T3.2.
- [x] **T3.2** "How claims are judged" (generated from the tolerance settings), "API & MCP", "API log", public receipt page styling · owner: claude · deps: T3.1 · V: L5
  - ✔ 2026-11-27: `/api/rules` (Tien OK) + the three tabs (`web/views.js`, helpers in `web/dom.js`); receipt page links back to the app. Checked in headless Chromium (1280 + 390 px).
- [x] **T3.3** Status badge + plan-fallback banners; `DEMO_TOGGLES` (guard off) for the video only · owner: claude · deps: T3.1 · V: L5
  - ✔ 2026-11-27: status badge, data-source banners, real guard switch (`guard:false` + `demo_toggles`, Tien OK); checked in headless Chromium with DEMO_TOGGLES=true.
- [x] **T3.4** Dockerfile + compose (web, bot, snapshot job) + health checks · owner: claude · deps: T2.8 · V: L5 — `bot` service added (profiles live/bot), 2026-11-27
  - 2026-11-27 (started before T2.8, Tien: "yes, start T3.4"): image + `web` + `snapshot` (profile `live`) + health check + `make docker-smoke` done; **left: the `bot` service** once T2.8 exists, then tick.
- [x] **T3.5** Choose a deploy target and create the account; set secrets on the platform · owner: tien — live at https://factcheck.appvibekit.com (2026-11-29; fresh database, nginx, Cloudflare)
  - 2026-11-28: step-by-step guide in `docs/DEPLOY.md` (VPS + Docker + nginx (was Caddy until 29 Nov), `.env`, moving `data/receipts.db` into the volume, the `harvest` service for ATH sweeps until 10 Dec 03:22 UTC, daily checks, credits). Ideal: done by 30 Nov.
- [x] **T3.6** Deploy + post-deploy smoke against the public URL · owner: claude · deps: T3.4 T3.5 · live · V: L5 L6
  - 2026-11-29 public smoke green: status (startup, live), TLS, http→https, UI, /docs, /api/log (no secrets), MCP initialize + tools/list, one live check (2 claims, receipt page 200). **Left:** a 2024 claim answered from snapshots, after Tien runs `harvest history` on the host (DEPLOY step 5A).
  - ✔ 2026-12-03: snapshot coverage from 28 Apr 2013 on the host; a 2024 check from Tien's browser (`r_imfvfNjU`): BTC $73,103.58 and $1.44T on 14 Mar 2024 from `snapshot`, both "outdated", 0 credits; README has the live URL.
- [x] **T3.7** Bug bash on desktop + phone + Telegram; file bugs as T3.x-bug · owner: tien — 2026-12-03: desktop, phone and Telegram OK, no bugs filed
- [x] **T3.8** Fix bugs found in T3.7 · owner: claude — 2026-12-03: none found
- [x] **T3.10** Self-hosted fonts + favicon (UI design review 2026-11-29, Tien: add) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: Inter, Space Grotesk and JetBrains Mono served as woff2 from `web/fonts/` (OFL licence file alongside, no new package dependency) with `@font-face` rules; the receipt page `/r/{id}` uses them too (its CSP allows `font-src 'self'`); an SVG favicon from the existing logo on both pages; no external font hosts; no CSP errors in headless Chromium.
  - ✔ 2026-11-29: variable Latin woff2 (Inter 47 KB, Space Grotesk 22 KB, JetBrains Mono 39 KB, fontsource 5.1.0) + OFL texts in `web/fonts/`; `@font-face` in `styles.css` and the receipt page; `favicon.svg`; receipt CSP gains `font-src 'self'` and `img-src 'self'`. Seen in headless Chromium at 1280 + 390 px: all three fonts loaded on both pages, no console/CSP errors.
- [x] **T3.11** Check-flow feedback (UI design review 2026-11-29, Tien: add) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: while a check runs, the trace lights one step at a time on a client timer and shows elapsed seconds, and the receipt's real step states replace it; a 60 s AbortController timeout ends with a clear message; a character counter (`n / 4000`) with a warning when a paste goes over the limit (no silent cut); a hint when Check is pressed with no text; date input `max` = today; Ctrl/Cmd+Enter submits; on ≤760 px the page scrolls to the results. Also: "Copied." clears after a few seconds; selecting a highlight keeps other open cards open; the badge says "CMC status unavailable" if `/api/status` fails; trace steps 3/5/6 get notes (coins and date resolved); the API log tab shows a call-count chip. New pure helpers in `lib.js` have node tests.
  - ✔ 2026-11-29: all AC items; no API or schema change (the 4,000 limit is a `lib.js` constant kept in sync with `Settings.max_text_chars` by a pytest). 20 behaviours checked in headless Chromium (slowed, hung and blocked requests via Playwright routes) at 1280 + 390 px.
- [x] **T3.12** Results hierarchy (UI design review 2026-11-29; Tien approved this change to the prototype layout, §4.16) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: the headline and a 5-count score strip sit at the top of the results in the main column; at ≤760 px the scorecard and "Reply you can post" come before the claim cards; the wording stays the same.
  - ✔ 2026-11-29: Scorecard card (headline + 5 tiles) heads the results; the sidebar card is "Reply you can post" (copy buttons, hidden when withheld or no claims); on ≤760 px a second copy of the reply shows under the scorecard and the sidebar one is hidden. Trace notes moved under each step name (they squeezed into a third column in the sidebar). 13 layout checks in headless Chromium at 1280 + 390 px.
- [x] **T3.13** Mobile header + keyboard focus (UI design review 2026-11-29, Tien: add) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: at ≤760 px the tagline is hidden and the header isn't sticky (or the badge is compact), so it takes ≤ 2 rows at 390 px; `:focus-visible` rings on highlighted claims, samples, tabs and buttons; the sticky sidebar gets a max height with its own scroll, so the scorecard bottom is reachable on a 768 px tall screen.
  - ✔ 2026-11-29: phone header = 2 rows (89 px at 390 and 320 px; was 3+), static; tabs scroll sideways with a fade; badge cut with … (full text in its title); `:focus-visible` rings incl. the highlights; sidebar scrolls on its own at ≥761 px. Checked in headless Chromium.
- [x] **T3.14** Receipt page share polish (UI design review 2026-11-29, Tien: add) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: `checked_at` formatted through `formatting.py` (same style as the app); a 5-count verdict row under the headline; `og:description` carries the counts; a static `og:image` PNG + `twitter:card`; tests check the formatted time, the score row and the og tags.
  - ✔ 2026-11-29: `formatting.format_datetime` ("29 Nov 2026 12:19 UTC"); 5-tile row under the headline (none when withheld or no claims); `share_description` ("1 correct · 4 wrong · 1 can't check · checked against CoinMarketCap data") in description/og/twitter tags; `web/og.png` 1200x630 (source `docs/og-image.html`) + `summary_large_image`. Checked in headless Chromium.
- [x] **T3.15** "View calls" from the run trace (Tien, 2026-11-30: a link in step 4 to this check's API log; chose the filtered-log option, REST change OK) · owner: claude · deps: T3.2 · V: L1 L2 L5
  - AC: step 4 of the trace links to `#api-log?check=<id>` after a check; the API log tab then lists only the rows behind that receipt's evidence (`call_id`s, unique), with "Show all calls" and "Open receipt"; works after a reload; `GET /api/log?ids=` (positive ints, ≤500, else 422); the trace's call/credit counts don't double-count a call shared by claims.
  - ✔ 2026-11-30: `db.api_log_by_ids`, `GET /api/log?ids=` (SPEC §8); `lib.checkCallIds` / `cachedCallIds` / `parseRoute`; "View calls →" in step 4; filtered API log with a note when calls came from the cache. Checked in headless Chromium at 1280 and 390 px.
- [x] **T3.16** Telegram bot link in the UI (Tien, 2026-12-03: users should find and add @FactorChecker_bot easily; plan approved) · owner: claude · deps: T3.7 · V: L1 L2 L5
  - AC: a Telegram icon link to https://t.me/FactorChecker_bot in the header (new tab, works without JS, 44 px tap target on phones); a "Telegram bot" how-to card in the API & MCP tab.
  - ✔ 2026-12-03: inline-SVG pill in `.ctl` (icon only at ≤760 px, same row as the badge); `TELEGRAM_BOT_URL` in lib.js; card with 3 steps; intro now "four ways"; 3 tests in tests/api/test_web.py.
- [x] **T3.9** Milestone review M3 = **feature freeze** · owner: tien — 2026-12-05 (Tien: "T3.9 OK"): mobile data and a friend on Telegram OK; features frozen

## M4 · Submission — Sun 6 → Tue 8 Dec (hard deadline 10 Dec 06:59 Bangkok)

- [x] **T4.1** `make eval-report` → `docs/EVAL_RESULTS.md` (incl. holdout) · owner: claude · V: L4 — `eval/report.py` + hand-written `eval/failure_notes.json`; targets, dev/holdout, the clean holdout run, by source, 5 worst failures (2026-11-27)
- [ ] **T4.2** README for judges (SPEC §12) with an architecture diagram (mermaid), a demo GIF, quick start in MOCK_MODE · owner: claude
  - 2026-11-27 draft done (Tien: "yes, start T4.2"): problem, quick start, mermaid pipeline, claim types & tolerances, all 13 CMC endpoints, evidence of real calls, eval summary, every channel, deploy, limitations. **Left:** the demo GIF (from the T4.7 recording; slot marked in README), the live URL (T3.6), the T4.3 section.
- [x] **T4.3** "What the API enabled / where it got in the way" from DEVLOG · owner: claude drafts, tien edits
  - 2026-11-27 Claude's draft is in README (5 enabled, 8 got-in-the-way points, each checked against the code); **left: Tien's edit**, then tick.
  - 2026-12-05 done (Tien: "T4.3 OK"): added the Startup history backfill and the free `/v1/key/info` to "enabled" (7 points now).
- [x] **T4.4** Basic-plan rehearsal: force plan errors and confirm graceful verdicts and snapshot use · owner: claude · V: L5 — `tests/api/test_plan_rehearsal.py`: 8 CMC failure kinds through REST, /r/{id}, status, log and MCP; snapshot fallback; key scrub (2026-11-27)
- [~] **T4.5** `/submission-check` all green · owner: claude
- [ ] **T4.6** Make the repo public (rotate keys if they ever touched history) · owner: tien
- [ ] **T4.7** Record the demo video (script in TIEN_PLAN §5) · owner: tien
- [ ] **T4.8** DoraHacks submission + X post #BuildwithCMC · owner: tien

## M5 · Judging — 10 → 25 Dec
- [ ] **T5.1** Daily uptime check of web + bot; no risky deploys · owner: tien
- [ ] **T5.2** Answer judge questions on DoraHacks · owner: tien

## Stretch (only after T3.9)
- [ ] S1 Browser bookmarklet: select text on any page → open Receipts prefilled.
- [ ] S2 Claim types: 24h volume, supply, ETF flows.
- [ ] S3 Public "leaderboard" of checked accounts (needs care, so skip by default).
- [ ] S4 Move the web UI's inline `style:` strings into classes, then drop `style-src 'unsafe-inline'` from the UI CSP (UI design review 2026-11-29).
