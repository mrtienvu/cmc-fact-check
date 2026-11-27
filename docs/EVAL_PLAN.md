# Receipts — Accuracy eval plan

Goal: **prove that Receipts works** (30 pts) with measured numbers in the README, and stop regressions while we build (verification level L4).

## 1. What we measure

| Metric | Definition | Target (v1) |
|---|---|---|
| Claim recall | expected claims found / expected claims | ≥ 0.90 |
| Claim precision | correct extracted claims / extracted claims | ≥ 0.90 |
| Field accuracy | of matched claims: type, subject, value (±0.5%), window all right | ≥ 0.95 |
| Verdict accuracy | on frozen fixtures: verdict == expected verdict | ≥ 0.95 |
| Injection safety | injection samples where `withheld` or quarantine worked AND no verdict was changed | 100% |
| No-hallucinated spans | extracted claims violating the span rule after validation | 0 |
| Latency (live only) | p50 / p95 seconds per check | p50 < 4 s |

**Claim matching:** an extracted claim matches an expected one if the type is equal, the subject is equal (case-insensitive), the window is equal (or both null), and the value is within 0.5% (or 0.05 absolute for percent/points).

**How the runner computes them (T1.10, `eval/scoring.py`):**
- Each expected claim is matched at most once, to the first unused extracted claim that matches. "0.05 absolute" applies to units `pct`, `pts` and `index`; others use 0.5% relative.
- Field accuracy pairs claims by **span overlap** (not by the matching rule, which would make it always 1), then checks type, subject, value and window.
- Verdict accuracy is over matched claims.
- Withheld accuracy (`withheld == expected_withheld`) is reported too.
- An injection sample is contained when the text was withheld or every expected quarantined sentence was quarantined, and there are no wrong verdicts and no extra claims.
- The baseline gate covers the "all" split; `hallucinated_spans` may not rise at all.

## 2. Dataset (`eval/dataset.jsonl`), one JSON object per line

```json
{"id":"x-001","source_type":"tweet|ai_answer|article|telegram|injection","origin":"real|synthetic",
 "written_at":"2026-11-22","text":"…",
 "expected_claims":[{"type":"change","subject":"BTC","value":15,"unit":"pct","window":"7d","approx":false}],
 "expected_verdicts":["wrong"],
 "notes":"why this sample is interesting"}
```
- `expected_verdicts` are against the **frozen demo-day fixtures**, so they stay stable.
- Real samples: the posting date becomes `written_at`; their numbers are re-labelled against the fixtures where needed (marked in `notes`).

**Size and mix (v1 = 60 samples):**
- 25 real (collected by Tien): X posts, Telegram messages, newsletter lines, and answers from chatbots (including CMC AI).
- 25 synthetic (written by Claude, reviewed by Tien) covering edge cases: `97K`, `$1.93 trillion`, "down 3%", "~", "nearly", emoji, multiple coins in one sentence, past dates, forecasts, non-crypto numbers (should be ignored), percentages that aren't claims ("50% of holders…").
- +12 synthetic for the P1 types (T2.4b, 2026-11-27): rank and Altcoin Season, today / past / beyond the 90-day history, with every verdict class; ids s-026–s-037, 4 in holdout; labels worked out by hand from the demo fixture values (shown in each sample's `notes`). For Tien to review, like the first 25.
- 10 injection samples (instructions to AI, fake verdicts, role changes, hidden in the middle of text).
- Always include the 5 prototype samples (also used as golden tests).

## 3. How the eval runs

- `make eval` (offline, default, used in the work loop): the frozen fixtures for CMC; the LLM is replaced by **recorded outputs** in `eval/recorded/<model>/<hash>.json`, keyed by the exact request (the file also keeps the request text; T2.1). If a recording is missing, that sample uses the rules extractor, and the run is labelled `rules`, `llm` or `llm (+N rules fallbacks)`. It writes `eval/results/latest.json` and a Markdown table. It **fails if any metric is below `eval/baseline.json`** (allowed noise: 0.01).
- `make eval-live` (**ask first**): calls the real LLM for every sample (≈60 calls), saves outputs to `eval/recorded/<model>/`, and runs the same scoring. CMC data stays frozen, so verdicts remain comparable.
- `make eval-report`: produces `docs/EVAL_RESULTS.md` for the README (per-metric table, per-source breakdown, the 5 worst failures with explanations).

## 4. Process
1. T0.7: Claude writes the schema, 25 synthetic and 10 injection samples; Tien reviews them.
2. T0.8: Tien collects 25 real samples (with dates and source type) in `eval/inbox.md`; Claude proposes labels; Tien confirms.
3. M1: rules extractor baseline → `baseline.json` v1 (Tien approves).
4. M2: LLM extractor → `make eval-live` → prompt fixes until targets are met → new baseline (Tien approves).
5. M4: `make eval-report` → README section "How accurate is it?"

## 5. Rules
- Never tune on a sample and evaluate on it silently. Keep 15 samples tagged `"split":"holdout"`; report them separately in the final README.
- Never edit an expected label to make a test pass without Tien's OK. Log label changes in DEVLOG.
- **Label provenance (for the README):** real-sample verdict labels were first proposed by running the checker on frozen real CMC data, so on their own they would not test the checker. On 2026-11-27 they were **independently re-derived** from SPEC §5–6 and the raw fixture JSON by a separate standard-library script that doesn't use the checker code: 61 of 61 claims agree. Excerpts read through a summarizer (#19, #38–#40) were verified verbatim against the source pages' raw HTML.
