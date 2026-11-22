#!/usr/bin/env bash
# Shared helpers for Receipts hooks. Hooks get JSON on stdin; we parse it with python3 (no jq needed).
ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
STATE="$ROOT/.claude/state"; mkdir -p "$STATE"
json_get() { python3 -c 'import json,sys
d=json.load(sys.stdin)
for k in sys.argv[1].split("."):
    d=d.get(k,"") if isinstance(d,dict) else ""
print(d if not isinstance(d,bool) else str(d).lower())' "$1"; }
has_make_target() { [ -f "$ROOT/Makefile" ] && grep -qE "^$1:" "$ROOT/Makefile"; }
