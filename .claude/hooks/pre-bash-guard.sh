#!/usr/bin/env bash
# PreToolUse(Bash): block secret leaks and unverified commits.
source "$(dirname "$0")/_lib.sh"
INPUT="$(cat)"
CMD="$(printf '%s' "$INPUT" | json_get tool_input.command)"
deny() { echo "BLOCKED by hook: $1" >&2; exit 2; }

# 1) Never read or print secrets
if printf '%s' "$CMD" | grep -Eq '(cat|less|more|head|tail|grep|sed|awk|bat|type)\b[^|;&]*\.env(\.local|\.production)?(\s|$|;|\|)'; then
  deny "reading .env is not allowed. Use .env.example, or ask Tien."
fi
if printf '%s' "$CMD" | grep -Eq '(^|[;&| ])(printenv|env)(\s*$|\s*[|;&])|echo[^|;&]*\$\{?(CMC_API_KEY|LLM_API_KEY|TELEGRAM_BOT_TOKEN)'; then
  deny "printing environment secrets is not allowed."
fi

# 2) Commits must pass the gate; never skip hooks; never force-push
if printf '%s' "$CMD" | grep -Eq 'git\s+commit'; then
  printf '%s' "$CMD" | grep -Eq -- '--no-verify|\s-n(\s|$)' && deny "git commit --no-verify is not allowed."
  cd "$ROOT"
  if has_make_target secrets-check; then
    make -s secrets-check >"$STATE/commit_gate.log" 2>&1 || { tail -n 20 "$STATE/commit_gate.log" >&2; deny "secrets-check failed. Do not commit; tell Tien."; }
  fi
  if has_make_target verify-fast; then
    make -s verify-fast >"$STATE/commit_gate.log" 2>&1 || { tail -n 40 "$STATE/commit_gate.log" >&2; deny "make verify-fast failed. Fix it before committing."; }
  fi
fi
if printf '%s' "$CMD" | grep -Eq 'git\s+push\s+.*(--force|-f(\s|$))'; then deny "force push is not allowed."; fi
exit 0
