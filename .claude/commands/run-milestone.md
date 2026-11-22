---
description: Loop the work loop over every task of one milestone until done or blocked
disable-model-invocation: true
---
Run the /next-task loop repeatedly for milestone $ARGUMENTS (e.g. M1), with auto-commit ON for this run.

- Only tasks inside that milestone, in order, respecting deps.
- `auto` tasks: no question. Other tasks: still post the plan and ask "Proceed?".
- After each task: `make verify` must be green before starting the next one.
- STOP immediately on: an `owner: tien` task · a `live` task · a 3rd failure · any eval metric below baseline · a spec/API conflict · milestone finished.
- On stop: print a table (task · status · levels passed · note) and the exact next action for Tien.
