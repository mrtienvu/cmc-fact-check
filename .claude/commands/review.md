---
description: Independent review of recent work against the spec, rules and acceptance criteria
disable-model-invocation: true
---
Review the changes for $ARGUMENTS (a milestone like M1, or "last N commits"; default: since the last review tag).
Report findings ranked blocker / should-fix / nit, each with file:line and why:
1. CLAUDE.md §4 rules: secrets, live calls in tests, verdicts decided outside `check/`, span rule, consistency rule, innerHTML with user/API text, missing evidence.
2. The AC of every task those commits claim to finish — list AC → test that proves it; flag ACs with no test.
3. Coverage of gated modules (check/, formatting.py, resolve/timing.py, extract/validate.py) at 100% branch.
4. Error paths: plan errors, 429, unknown coin, no data for date, LLM invalid JSON, oversized input.
5. Judge's view: anything that would break or confuse in the demo.
Do not fix anything. Propose fix tasks for docs/TASKS.md and ask Tien which to add.
