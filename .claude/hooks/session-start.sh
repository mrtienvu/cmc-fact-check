#!/usr/bin/env bash
# SessionStart: give Claude the current state so the work loop starts from facts, not memory.
source "$(dirname "$0")/_lib.sh"; cat >/dev/null
cd "$ROOT" || exit 0
echo "## Session context (from hook)"
echo "Branch: $(git branch --show-current 2>/dev/null || echo 'no git yet')"
echo "Uncommitted: $(git status --porcelain 2>/dev/null | wc -l | tr -d ' ') file(s)"
if [ -f docs/TASKS.md ]; then
  echo "In progress: $(grep -m1 -E '^- \[~\]' docs/TASKS.md | sed 's/^- //' || true)"
  echo "Next open:   $(grep -m1 -E '^- \[ \]' docs/TASKS.md | sed 's/^- //' || true)"
fi
[ -f "$STATE/last_verify.txt" ] && echo "Last verify: $(cat "$STATE/last_verify.txt")"
[ -f docs/DEVLOG.md ] && { echo "DEVLOG tail:"; tail -n 5 docs/DEVLOG.md; }
echo "Reminder: follow CLAUDE.md §6. The Stop hook runs 'make verify-fast' before you can finish."
exit 0
