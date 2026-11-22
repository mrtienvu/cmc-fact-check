#!/usr/bin/env bash
# Stop: Claude may not finish while code changes are unverified.
# Runs `make verify-fast` (lint + unit + golden + offline eval) when src/tests/web/eval changed since the last green run.
# On failure: exit 2 → Claude keeps working with the failure summary. After 3 consecutive blocks, it lets Claude stop
# but tells it to report the failure to Tien (prevents endless loops).
source "$(dirname "$0")/_lib.sh"
INPUT="$(cat)"
cd "$ROOT" || exit 0
has_make_target verify-fast || exit 0          # before T0.2 there is nothing to verify
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

FP="$( { git diff HEAD --stat -- src tests web eval Makefile pyproject.toml 2>/dev/null; git ls-files --others --exclude-standard -- src tests web eval | xargs -r md5sum 2>/dev/null; git diff HEAD -- src tests web eval 2>/dev/null; } | md5sum | cut -d' ' -f1)"
LAST_GREEN="$(cat "$STATE/last_green_fp" 2>/dev/null || true)"
[ "$FP" = "$LAST_GREEN" ] && { rm -f "$STATE/stop_blocks"; exit 0; }

if timeout 540 make -s verify-fast >"$STATE/verify.log" 2>&1; then
  echo "$FP" > "$STATE/last_green_fp"; rm -f "$STATE/stop_blocks"
  echo "$(date -u +%FT%TZ) GREEN verify-fast" > "$STATE/last_verify.txt"
  exit 0
fi

N=$(( $(cat "$STATE/stop_blocks" 2>/dev/null || echo 0) + 1 )); echo "$N" > "$STATE/stop_blocks"
echo "$(date -u +%FT%TZ) RED verify-fast (attempt $N)" > "$STATE/last_verify.txt"
if [ "$N" -ge 3 ]; then
  rm -f "$STATE/stop_blocks"
  printf '{"systemMessage":"verify-fast is still failing after 3 attempts. Claude must report the failure to Tien instead of claiming done. See .claude/state/verify.log"}\n'
  exit 0
fi
{ echo "You cannot finish yet: 'make verify-fast' FAILED (attempt $N of 3). Do not claim the task is done."
  echo "Fix the failures below, re-run 'make verify-fast', then finish. Last output:"
  grep -E 'FAIL|Error|error:|failed|AssertionError|below baseline' "$STATE/verify.log" | head -n 25
  echo "--- tail ---"; tail -n 25 "$STATE/verify.log"; } >&2
exit 2
