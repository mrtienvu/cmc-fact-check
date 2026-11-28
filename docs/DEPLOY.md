# Deploy guide: run Receipts on the deploy host (T3.5)

For Tien. Follow the steps in order; every command is copy-paste, with placeholders in
`<angle brackets>`. Never paste a key into chat, a commit, or this file.

**Deadlines**

| When | What must be true |
|---|---|
| **30 Nov 23:59 UTC** (ideal) | The host runs web, snapshot job, bot and the ATH sweep, with your local database copied in. November's credits are free; December's are budgeted (step 9). |
| **10 Dec 03:22 UTC** (10:22 Bangkok) | **Hard deadline.** The Startup plan ends; the same key goes back to Basic. The ATH sweep must have been running on the host until this moment. |
| 10 – 25 Dec | Judging. The demo must stay up. |

**What runs on the host** (one Docker image, four services, one shared SQLite volume):

| Service | Profile | Does | CMC credits |
|---|---|---|---|
| `web` | (always) | web app, REST API, receipt pages, MCP at `/mcp` | per check, capped at `DAILY_CREDIT_BUDGET` |
| `snapshot` | `live` | hourly snapshot of prices, global metrics, Fear & Greed, RWA; plus top-50 ATH while on Startup | ~5/run on Startup, ~4 on Basic |
| `bot` | `live` | Telegram bot (long polling) | per check |
| `harvest` | `harvest` | **ATH sweep** of the top 1,000 coins, hourly, **until 10 Dec 03:22 UTC**; then it idles | 4/sweep ≈ 96/day |

---

## 1. Pick and prepare the host

Any Linux VPS works: 1 vCPU, 1 GB RAM, **10 GB disk** (the database is ~85 MB now and grows
~4 MB/day), a public IPv4, and a domain or subdomain you can point at it (for HTTPS).
It must stay up 24/7 until 25 Dec.

On the host, as a user with sudo:

```bash
# Docker Engine + the compose plugin (Debian/Ubuntu)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"      # then log out and back in
docker compose version               # needs v2.20+ (for env_file "required: false")

# keep the clock right (the deadline and the daily credit cap are in UTC)
timedatectl                           # "System clock synchronized: yes"
```

Point your DNS name at the host now (an `A` record, e.g. `receipts.<your-domain>` → the host's
IP), so HTTPS works in step 6.

## 2. Get the code onto the host

The repo is private until T4.6. Either:

**a) git with a deploy key (recommended: updates are a `git pull`)**

```bash
ssh-keygen -t ed25519 -f ~/.ssh/receipts_deploy -N ""
cat ~/.ssh/receipts_deploy.pub
# GitHub → the repo → Settings → Deploy keys → Add (read-only), paste the line above
GIT_SSH_COMMAND="ssh -i ~/.ssh/receipts_deploy" git clone git@github.com:<owner>/<repo>.git receipts
cd receipts
git config core.sshCommand "ssh -i ~/.ssh/receipts_deploy"
```

**b) or copy it from your machine** (run this on *your machine*, from the repo folder):

```bash
rsync -av --exclude .env --exclude 'data/' --exclude .venv --exclude .git \
  ./ <user>@<host>:~/receipts/
```

Either way, the folder on the host is `~/receipts` from here on. The Docker volume will be named
after it: `receipts_receipts-data`.

## 3. Create `.env` on the host

```bash
cd ~/receipts
cp .env.example .env
chmod 600 .env
nano .env
```

Set these (leave the rest as in `.env.example`):

| Variable | Value |
|---|---|
| `MOCK_MODE` | `false` |
| `CMC_API_KEY` | your CMC key (the Startup key; it becomes Basic on 10 Dec by itself) |
| `CMC_PLAN` | `basic` (only a fallback label; the app reads the real plan from CMC hourly) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | as in your local `.env` |
| `TELEGRAM_BOT_TOKEN` | the BotFather token |
| `BASE_URL` | `https://receipts.<your-domain>` (receipt links, and `/mcp` only accepts this host) |
| `PORT` | `127.0.0.1:8000` (only the HTTPS proxy on this host can reach the app) |
| `DAILY_CREDIT_BUDGET` | `450` (**keep it at 450 or lower for all of December**, see step 9) |
| `SNAPSHOT_INTERVAL_MIN` | `60` |
| `DEMO_TOGGLES` | `false` |

Copy the values by hand from your local `.env`; don't send the file through chat or email.
Check that nothing secret is printed: `grep -c "=" .env` shows only a count.

## 4. Build the image and run a mock-mode smoke test

```bash
cd ~/receipts
sudo apt install -y curl              # if missing
bash tests/smoke/docker_smoke.sh
```

Every line should say `ok`. It builds the image and runs it in mock mode on port 18000: no keys,
no credits. (The host needs only Docker and curl; no Python, uv or make.)

## 5. Move your local database to the host (the snapshots and the 2013–2025 history)

Your local `data/receipts.db` holds what the app falls back on during judging: ~100,000 days of
coin history, global history, and the all-time highs. **The deployed app has none of it until you
copy it.** Do the switchover in one sitting:

**5a. On your machine: stop the local jobs.** Stop the local ATH sweep (ask Claude to stop it,
or Ctrl-C the terminal that runs `make harvest ARGS="ath"`), any local `make snapshot`, and any
local `make bot`. Then make a clean single-file copy (safe even with WAL files around):

```bash
cd <your local repo>
uv run python -c "import sqlite3; s=sqlite3.connect('data/receipts.db'); d=sqlite3.connect('data/receipts-deploy.db'); s.backup(d); d.close(); print('ok')"
ls -la data/receipts-deploy.db                # ~85 MB
scp data/receipts-deploy.db <user>@<host>:~/receipts/
```

**5b. On the host: put it into the Docker volume** (before the app starts writing its own):

```bash
cd ~/receipts
docker compose --profile live --profile harvest create --build   # image + volume, starts nothing
docker volume ls | grep receipts-data                        # → receipts_receipts-data
docker run --rm -v receipts_receipts-data:/data -v "$PWD":/src alpine sh -c \
  'cp /src/receipts-deploy.db /data/receipts.db && rm -f /data/receipts.db-wal /data/receipts.db-shm && chown 10001:10001 /data/receipts.db && ls -la /data'
rm receipts-deploy.db
```

The `chown 10001` matters: the app runs as the non-root user `receipts` (uid 10001) and must be
able to write the file.

## 6. HTTPS in front of the app (Caddy)

```bash
sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
receipts.<your-domain> {
    reverse_proxy 127.0.0.1:8000
}
EOF
sudo systemctl reload caddy
```

Caddy gets the certificate by itself. Open ports 80 and 443 in the host's firewall; port 8000
stays private because `.env` binds it to `127.0.0.1`.

## 7. Start everything

```bash
cd ~/receipts
docker compose --profile live --profile harvest up -d --build
docker compose --profile live --profile harvest ps
```

Expect `web` (healthy), `snapshot`, `bot`, `harvest`, all `Up`. All four restart by themselves
after a crash or a host reboot (`restart: unless-stopped`).

**Only one bot may poll the token**: if the `bot` log says `Conflict`, a local `make bot` is
still running somewhere. Stop it.

## 8. Check that it works (5 minutes)

```bash
B=https://receipts.<your-domain>

curl -s $B/api/status
#   "plan": "startup" (read from CMC; "basic" after 10 Dec), "mock_mode": false,
#   "snapshot_coverage": {"from": "2013-04-28...", "to": "<today>..."}

curl -s $B/api/check -H 'content-type: application/json' \
  -d '{"text": "BTC was at $73K on that day.", "written_at": "2024-03-14"}' | head -c 600
#   answered from the saved 2024 history (evidence "served_from": "snapshot")

docker compose logs --tail 5 harvest
#   "ath 2026-...: saved 1000, credits 4"   (one line per hour)
docker compose logs --tail 5 snapshot
#   "snapshot ...: saved ..., credits 5"
```

Then, by hand:
- Open `$B` in a browser and check one of the samples.
- Send `/start` and one claim to the Telegram bot.
- MCP: point the MCP Inspector or LibreChat at `$B/mcp` (README, "From an AI agent").
- Send me the public URL: T3.6 (post-deploy smoke) and the README's demo link need it.

## 9. Credits until the plan ends

| Window | Budget | Planned use |
|---|---|---|
| now → 30 Nov | November's 450,000 (resets 1 Dec 00:00 UTC) | anything; ~1,100 used so far |
| 1 Dec → 10 Dec 03:22 UTC | **≤ ~4,160 total ≈ 455/day** | sweep 96 + snapshot ~120 + checks |
| 10 Dec → 31 Dec (Basic) | 450/day app cap ≈ 9,840 | snapshot ~96/day + checks |

Why December is tight: the same key goes back to Basic (15,000/month) in the middle of the month,
and CMC may keep one counter for December. To print the numbers on the host:
`docker compose run --rm --no-deps web python -m receipts.harvest plan` (no calls).

Credits per day, from the app's own log (run on the host):

```bash
docker compose exec web python -c "import sqlite3; c=sqlite3.connect('/app/data/receipts.db'); [print(r) for r in c.execute(\"select substr(ts,1,10) d, sum(credits) from api_log where served_from='live' group by d order by d desc limit 10\")]"
```

If a December day goes above ~455, lower `DAILY_CREDIT_BUDGET` in `.env` and run
`docker compose --profile live --profile harvest up -d` again.

## 10. Keep the ATH sweep running until 10 Dec 03:22 UTC

The `harvest` service does this by itself. Your job is to notice if it stops.

**Once a day until 10 Dec (1 minute):**

```bash
cd ~/receipts
docker compose --profile harvest ps harvest           # STATUS "Up ..."
docker compose logs --since 3h harvest                # 3 lines "saved 1000, credits 4"
```

| You see | Do |
|---|---|
| `Up` and a line every hour | nothing |
| `Exited` / `Restarting` | `docker compose logs --tail 30 harvest`, then `docker compose --profile harvest up -d harvest` |
| `ath: ...` error lines (CMC refused) | check `curl -s $B/api/status` plan; if it says `startup`, the error is temporary; it retries next hour |
| no new lines for > 2 h but `Up` | `docker compose --profile harvest restart harvest` |
| the host rebooted | nothing: the services come back by themselves; check `ps` |

**On 10 Dec, after 03:22 UTC (10:22 Bangkok):**

```bash
curl -s $B/api/status                    # "plan": "basic" (within an hour of the change)
docker compose logs --tail 3 harvest     # "the key is back on basic; sweeps stop" or "past ...",
                                         # then "done; idling until the container is stopped."
```

Then try an ATH claim on the web app: "BTC's all-time high is $126K" should still get a verdict,
with a rule saying it comes from Receipts' snapshot. After that you may stop the idle service:
`docker compose --profile harvest stop harvest` (optional; it costs nothing while idle).

## 11. Updates, backups, logs

```bash
# update to the latest code (on the host)
cd ~/receipts && git pull && docker compose --profile live --profile harvest up -d --build

# back up the database (keep one copy off the host before 10 Dec and before judging)
docker compose exec web python -c "import sqlite3; s=sqlite3.connect('/app/data/receipts.db'); d=sqlite3.connect('/app/data/backup.db'); s.backup(d); d.close()"
docker compose cp web:/app/data/backup.db ./receipts-backup-$(date -u +%Y%m%d).db

# logs
docker compose logs --tail 50 web
docker compose logs -f harvest
```

Don't run `docker compose down -v`: `-v` deletes the volume, and with it the history that can't
be fetched again on Basic.

## 12. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `web` never becomes healthy | `docker compose logs web`. Usually a typo in `.env`. |
| `/mcp` rejects requests (a 4xx about the Host header) | `BASE_URL` doesn't match the domain you call (DNS-rebinding protection). Fix it in `.env`, `up -d`. |
| every check says "Can't check (plan)" | `CMC_API_KEY` wrong or missing; `/api/status` shows `last_plan_error`. |
| checks are refused with "credit budget" | the day reached `DAILY_CREDIT_BUDGET`; it resets at 00:00 UTC (step 9). |
| bot log: `Conflict: terminated by other getUpdates` | a second bot is polling the token; stop the local one. |
| `sqlite3.OperationalError: attempt to write a readonly database` | the copied DB isn't owned by uid 10001; redo the `chown` in step 5b. |
| `/api/status` `snapshot_coverage.from` is today, not 2013 | the local DB wasn't copied into the volume; redo step 5 (stop the services first). |
| disk full | `df -h`; `docker system prune` (without `--volumes`). |

When it's all green, reply to Claude with: "T3.5 done, URL: https://receipts.<your-domain>".
Claude then runs T3.6, the post-deploy smoke test against that URL.
