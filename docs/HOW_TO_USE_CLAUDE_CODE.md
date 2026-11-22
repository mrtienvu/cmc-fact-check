# How to build Receipts with Claude Code

`CLAUDE.md` holds the rules Claude follows, `docs/TASKS.md` the order of work, and `docs/SPEC.md` the contract.
Your job: **start the loop, answer "Proceed?", approve live calls and baselines, review at milestones, and do the `owner: tien` steps.**
Official Claude Code docs: https://code.claude.com/docs/en/overview

---

## 1. One-time setup (Windows → WSL2 recommended)

`make`, `uv` and Docker assume Linux, so work inside WSL2 (Ubuntu).

```powershell
# Admin PowerShell, once
wsl --install        # then reboot
```
```bash
# Ubuntu (WSL)
sudo apt update && sudo apt install -y make git curl
curl -LsSf https://astral.sh/uv/install.sh | sh          # uv
curl -fsSL https://claude.ai/install.sh | bash            # Claude Code (native installer)
claude --version
# Copy the project into WSL for speed:
cp -r /mnt/c/Users/vngt/Claude/Projects/cmc ~/receipts && cd ~/receipts
```
- Docker Desktop with the WSL2 backend (needed from T3.4).
- VS Code with the "WSL" remote + the "Claude Code" extension, if you prefer an IDE. It uses the same CLAUDE.md, commands and settings.
- After T0.2: `cp .env.example .env` and paste the keys **yourself**.

## 2. What's in the repo for Claude

| Path | Purpose |
|---|---|
| `CLAUDE.md` | Rules, stack, the verification ladder (L1–L6), the work loop, when to stop |
| `docs/SPEC.md` | What to build: claim types, timing, tolerances, pipeline, interfaces |
| `docs/TASKS.md` | Ordered tasks with AC, owner, and the verification levels required |
| `docs/EVAL_PLAN.md` | Accuracy metrics, dataset format, the no-regression gate |
| `docs/CMC_API_NOTES.md` | API facts; Claude may only use what's written here |
| `docs/prototype/index.html` | Clickable UI reference |
| `.claude/settings.json` | Tests and lint run freely; commits, pushes, live calls and new dependencies ask first; `.env` is unreadable |
| `.claude/hooks/` | lint after edits, a commit gate, a stop gate, a secrets guard, session context (see §4) |
| `.claude/commands/` | `/next-task`, `/run-milestone`, `/verify`, `/eval`, `/review`, `/submission-check` |

## 3. The daily loop

```bash
cd ~/receipts && claude
```
**Start of session:**
> Read CLAUDE.md, docs/TASKS.md and the end of docs/DEVLOG.md. Tell me where we are and what's next.

**Mode A: one task at a time** (default; use it for M0, and for anything touching extraction or verdicts)
```
/next-task
```
Claude picks the task → posts the plan with the verification levels → you answer **yes / change: … / skip** → it writes failing tests, builds, runs the levels (up to 3 fix attempts), updates TASKS/DEVLOG, proposes a commit, and stops.

**Mode B: a milestone run** (once you trust the flow)
```
/run-milestone M1
```
Claude loops task after task with auto-commit, but **always stops** at your tasks, live calls, the 3rd failure, eval drops, spec conflicts and the milestone end. Check in every 20–30 minutes.

**Any time:**
- `/verify`: runs `make verify` (L1–L5) and explains any failure.
- `/eval`: runs the offline eval, compares it with the baseline, and shows the 5 worst misses.
- `/review M1`: an independent review of the milestone against SPEC + rules; it proposes fix tasks.

**End of session:**
> Append today's summary and open questions to DEVLOG, then stop.

Then `/clear`. Every session starts fresh from the files, so nothing is lost.

## 4. Hooks: why Claude can't say "done" while checks are failing

`.claude/settings.json` registers 4 hooks (scripts in `.claude/hooks/`, run through `bash`, so they work in WSL):
- **SessionStart:** Claude starts every session knowing the branch, uncommitted files, the next task and the last verify result.
- **After each Python edit:** auto-format and lint that file; errors go straight back to Claude.
- **Before each shell command:** blocks reading `.env`, printing secrets, `--no-verify` and force-push. **Every `git commit` first runs `secrets-check` and `verify-fast`, and is blocked if they fail.**
- **Stop gate:** when Claude tries to finish, `make verify-fast` runs if code changed. If it fails, Claude has to keep fixing. After 3 failures it may stop, but only to report the failure to you.

Check them: type `/hooks` in Claude Code to see the registered hooks. Requirements: `python3` and `uv` in WSL. The first time, Claude Code may ask you to review and trust the project's hooks. Read the scripts, they're short, then accept.
If a hook misbehaves, don't let Claude edit it. Look at `.claude/state/verify.log` and decide yourself.

## 5. Habits that keep quality high
- **Plan mode for the hard tasks:** press `Shift+Tab` until Plan mode before T1.6 (checkers), T1.9 (pipeline), T2.1 (LLM extractor) and T3.1 (UI port). Approve the plan, switch back, then say "implement the approved plan".
- **Ask for proof, not promises:** "Show me the failing test you wrote first", "Run make golden and paste the summary", "Which AC is covered by which test?"
- **Guard the eval:** never let Claude edit labels or the baseline to make numbers pass. It must ask you, and you decide.
- **Small tasks:** if a plan touches more than about 300 lines, say "split it".
- **API truth:** if Claude says a field "probably" exists, reply "Check CMC_API_NOTES or the probe fixture; if missing, add a probe task."
- **Commits are your undo:** "revert the last commit and re-plan T#.#".
- **`/status`** shows which settings and permissions are loaded.

## 6. Prompts for your moments

| Moment | Say |
|---|---|
| T0.1 done | "T0.1 done; the key is in .env. Continue." |
| T0.5 probe | "Yes, run make probe. Report credits and what changed in CMC_API_NOTES. Never print the key." |
| T0.8 samples ready | "eval/inbox.md has 25 real samples. Run T0.9: propose labels in a table; I'll confirm." |
| Baseline approval | "Show eval/results/latest.md vs the baseline. Explain every change > 0.02. I approve / don't approve the new baseline." |
| T2.3 live eval | "Yes, run make eval-live once (about 60 calls). Then propose prompt fixes; don't run again without asking." |
| T2.7 bot token | "Token is in .env as TELEGRAM_BOT_TOKEN. Continue with T2.8." |
| Bug found | "Bug: <steps → actual → expected>. Add it as T3.x-bug with AC and a failing test, then fix it." |
| Running late | "Re-plan the remaining tasks to fit by <date> using the cut list in TIEN_PLAN D5." |
| Before submitting | "/submission-check" |

## 7. When things go wrong

| Symptom | Do |
|---|---|
| Off-plan edits | "Stop. Revert changes outside the task. Re-read CLAUDE.md §6 and re-plan." |
| Same failure 3× | Claude stops by itself. Ask: "5-line diagnosis and 2 options." Pick one. |
| Eval dropped | "Show which samples got worse and why. Don't change labels or the baseline." |
| The API differs from the notes | "Update CMC_API_NOTES with the probe evidence and propose SPEC changes; don't code around it silently." |
| Confused context | `/clear`, then "Read CLAUDE.md, TASKS.md, the end of DEVLOG; continue." |
| A key was committed | Rotate it at the provider **first**, then ask Claude to purge it from history before the repo goes public. |
