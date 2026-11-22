---
description: Run the offline accuracy eval and compare with the baseline
disable-model-invocation: true
---
Run `make eval`. Then show:
1. A metrics table: current vs eval/baseline.json vs targets in docs/EVAL_PLAN.md (recall, precision, field accuracy, verdict accuracy, injection safety, span violations) — non-holdout and holdout separately.
2. The 5 worst samples: text excerpt, expected vs extracted claims, the root cause (prompt, rule, resolver, checker, label?).
3. Proposed fixes, each as a candidate task with AC.
Never edit labels or the baseline. If $ARGUMENTS contains "live", STOP and ask Tien before running `make eval-live` (state the number of LLM calls).
