# Tien's plan — Receipts (fact-checker) for the CMC API Hackathon

Claude Code writes the code. **I own:** accounts and keys, decisions, real-world eval data, approving baselines, milestone reviews, the demo, and the submission.
Deadline: **9 Dec 23:59 UTC = Thu 10 Dec, 06:59 Bangkok**. Target: **submit Tue 8 Dec evening**.

---

## 1. Decisions (and when)

| # | Decision | Recommendation | By |
|---|---|---|---|
| D1 | Solo or team | Solo is fine. A teammate could own the Telegram bot + video. | 23 Nov |
| D2 | LLM for extraction (dev + public demo) | My own provider key with a hard spend limit, behind my own LiteLLM if I like. **Not** ELCA's Phoeniqs or internal LibreChat, unless I get explicit permission. | 28 Nov |
| D3 | Deploy target | A small VPS with docker compose (web + bot + snapshot job, SQLite volume), or a PaaS with a persistent disk | 2 Dec |
| D4 | Approve eval baselines | Only when the numbers make sense; holdout stays untouched | 27 Nov, 1 Dec |
| D5 | Cut list if late | Cut in this order: Stretch → P1 claim types (except rwa_premium) → MCP HTTP transport → bot group mode. Never cut: web checker, verdict engine, eval, fallback. | at each review |

## 2. Accounts and keys checklist

- [ ] CMC developer account → API key
- [ ] DoraHacks registration with the **same email** → check the key shows Startup tier
- [ ] DoraHacks "Ask Questions": *"Do the event Startup-tier keys stay active through judging (10–25 Dec)?"*
- [ ] GitHub repo (private until 8 Dec)
- [ ] `.env` created from `.env.example`; key pasted by me, never in chat
- [ ] LLM provider key + spend limit (D2)
- [ ] Telegram: create the bot via @BotFather → token into `.env`; set name, description, `/start` text, avatar
- [ ] Deploy account (D3)

## 3. Day by day (≈1–2 h weekdays, ≈4 h weekends)

| Date | Milestone | My part |
|---|---|---|
| **Sun 22 Nov** | M0 | Accounts. Install tools (HOW_TO §1). Start Claude Code: `/next-task` → T0.2, T0.3, T0.4. Approve the T0.5 live probe. |
| **Mon 23 Nov** | M0 | Review the frozen fixtures (T0.6) and the synthetic eval samples (T0.7). **Start collecting 25 real samples (T0.8):** screenshots or copies of X posts with numbers, 5 chatbot answers (ask CMC AI, ChatGPT and others about BTC/ETH/SOL prices and changes), Telegram/news lines. Save the text + date + link in `eval/inbox.md`. |
| Tue 24 – Thu 26 Nov | M1 | Evenings: `/run-milestone M1`. Confirm the labels Claude proposes for the real samples (T0.9). |
| **Fri 27 Nov** | M1 review | `make verify`; look at the eval table; approve baseline v1. **Start the snapshot job and keep it running (T1.12).** Decide D2. |
| Sat 28 – Sun 29 Nov | M2 | LLM key in `.env` (T2.2). Approve `make eval-live` (about 60 calls). Create the Telegram bot (T2.7). |
| Mon 30 Nov – Tue 1 Dec | M2 review | Test from LibreChat (MCP) and Telegram. Approve baseline v2. Decide D3. |
| Wed 2 – Sat 5 Dec | M3 | Deploy account + secrets (T3.5). **Sat 5 Dec: bug bash (T3.7) → feature freeze.** |
| Sun 6 Dec | M4 | Review the README and EVAL_RESULTS. Record the video (§5). |
| Mon 7 Dec | M4 | `/submission-check`; final deploy; test from my phone on mobile data. |
| **Tue 8 Dec** | M4 | Repo public · DoraHacks submission · X post. |
| Wed 9 Dec | buffer | Only for emergencies. |
| 10 – 25 Dec | M5 | Daily check of web + bot; answer judges; no risky changes. |

## 4. Review gates (my checklists)

**M1 (27 Nov):** `make verify` green on my machine · the 5 golden samples give the prototype's verdicts · eval table looks sensible (rules extractor) · forcing a plan error gives `cant_check` (reason plan), not a crash · `make secrets-check` clean.

**M2 (1 Dec):** LLM extraction meets ≥ 0.90 recall and precision (non-holdout) · injection samples: 100% safe · a real check works from web, LibreChat MCP and Telegram · the receipt link opens on my phone.

**M3 (5 Dec, freeze):** the public URL works on mobile data · Telegram works for a friend · nothing says TODO or lorem · the API log shows real calls · the status badge is correct.

## 5. Demo video script (2:30)
1. **Hook (10 s):** a real hype tweet on screen: "BTC up 15% this week, Fear & Greed 72". "Is any of this true?"
2. **Check (35 s):** paste it into Receipts → the highlights turn red and green → open one claim: claimed vs CMC, the rule, the API call.
3. **Reply (15 s):** copy the reply and show it posted under the tweet (a test account).
4. **AI answers (25 s):** paste an answer from a chatbot (e.g. CMC AI) → dominance wrong, ETH roughly right. "Use it on what bots tell you, too."
5. **Old post (15 s):** a re-shared post from 3 weeks ago → "True then, outdated now".
6. **Telegram (20 s):** forward a message to the bot → receipt in chat → tap the full receipt.
7. **Trust (20 s):** the injection post: the guard quarantines the hidden instruction; with the guard off, the result is withheld. "Verdicts are computed in code, not by AI."
8. **Proof (10 s):** the eval table: "measured on 60 labelled samples".
9. **Close (10 s):** the endpoints used, the repo link, #BuildwithCMC.

## 6. X post (draft)
> Crypto Twitter is full of numbers. Most of them are never checked.
> I built **Receipts** for #BuildwithCMC: paste or forward any post or AI answer, and every price, % move, dominance and Fear & Greed claim gets checked against @CoinMarketCap data *for the day it was written*, with a receipt you can post.
> Demo: <video> · Try it: <url> · Code: <repo>

## 7. Rules I enforce
- Keys only in `.env` or platform secrets. Never in chat.
- I approve every live call batch and every baseline change.
- Feature freeze on Sat 5 Dec, whatever is unfinished.
- If a milestone slips by more than 1 day → apply the cut list (D5) at once.
