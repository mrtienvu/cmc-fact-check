#!/usr/bin/env bash
# PostToolUse(Edit|Write|MultiEdit): auto-format + lint the edited Python file; feed remaining errors back (exit 2).
source "$(dirname "$0")/_lib.sh"
INPUT="$(cat)"
FILE="$(printf '%s' "$INPUT" | json_get tool_input.file_path)"
case "$FILE" in *.py) ;; *) exit 0;; esac
[ -f "$FILE" ] || exit 0
command -v uv >/dev/null 2>&1 || exit 0
[ -f "$ROOT/pyproject.toml" ] || exit 0
cd "$ROOT"
uv run --quiet ruff format "$FILE" >/dev/null 2>&1 || true
OUT="$(uv run --quiet ruff check --fix "$FILE" 2>&1)"
if [ $? -ne 0 ]; then
  { echo "ruff found problems in $FILE that it could not auto-fix. Fix them now:"; echo "$OUT" | tail -n 30; } >&2
  exit 2
fi
exit 0
