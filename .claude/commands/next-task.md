---
description: One turn of the Receipts work loop — pick, plan, ask, test-first build, verify, record, commit
disable-model-invocation: true
---
Follow CLAUDE.md §6 exactly for ONE task. $ARGUMENTS (if a task ID is given, use it after checking its deps).

1. Read docs/TASKS.md, the last 30 lines of docs/DEVLOG.md, and run `git status`. Stop if the tree has changes you didn't make.
2. Pick the first `[ ]` task with all deps `[x]`. If it is `owner: tien`: STOP, tell Tien the exact steps and the exact reply you need.
3. Mark it `[~]`. Post the plan: goal · files · tests to add · verification levels from the task's **V:** line · live calls/credits · risks. End with "Proceed? (yes / change / skip)" and wait (unless the task is tagged `auto`).
4. Write the failing tests for each AC first; run them and show that they fail for the right reason.
5. Implement in small steps.
6. Run every required level (`make lint`, `make test`, `make golden`, `make eval`, `make smoke` as listed). Fix and re-run, max 3 attempts. On the 3rd failure: stop with the output, a diagnosis and 2 options.
7. Self-review the diff vs the AC, CLAUDE.md §4 and docs/SPEC.md. Map each AC → the test that proves it.
8. Tick `[x]` with a one-line note; append to DEVLOG: date · task · change · levels passed · surprises. Never change eval/baseline.json without Tien's explicit OK.
9. `make secrets-check`; propose a conventional commit message; commit when Tien approves (or auto-commit if enabled this session).
10. Report in 3 lines: done (levels passed) / next task / what Tien must do.
