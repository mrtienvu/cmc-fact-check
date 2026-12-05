# Deploy guide: run Receipts on the deploy host (T3.5)

For Tien. Follow the steps in order; every command is copy-paste, with placeholders in
`<angle brackets>`. Never paste a key into chat, a commit, or this file.

**Deadlines**

| When | What must be true |
|---|---|
| **30 Nov 23:59 UTC** | The host runs web, snapshot job, bot and the ATH sweep, **and the 2013–2025 history is filled** (step 5, ~1,100–2,500 credits). November's credits are free; December's are budgeted (step 9), so don't backfill in December. |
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
| `LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_MODEL` | optional second LLM provider, tried when the first fails (leave empty to skip) |
| `LLM_BUDGET_S` | `35` (total LLM time; the primary gets half when a fallback LLM is set; past it the rule extractor answers; must be below `CHECK_TIMEOUT_S`, or the app refuses to start) |
| `CHECK_TIMEOUT_S` | `50` (per check: CMC claims not fetched shortly before it become "can't check"; a hang elsewhere answers 504; `CHECK_TIMEOUT_S + RECAPTCHA_TIMEOUT_S` must be ≤ 57, under the UI's 60 s abort) |
| `TELEGRAM_BOT_TOKEN` | the BotFather token |
| `BASE_URL` | `https://receipts.<your-domain>` (receipt links, and `/mcp` only accepts this host) |
| `PORT` | `127.0.0.1:8000` (only the HTTPS proxy on this host can reach the app) |
| `DAILY_CREDIT_BUDGET` | `450` (**keep it at 450 or lower for all of December**, see step 9) |
| `SNAPSHOT_INTERVAL_MIN` | `60` |
| `DEMO_TOGGLES` | `false` |
| `REQUIRE_API_KEY` | `true` (REST and `/mcp` callers need an API key; the web page needs none, see 3b) |
| `API_KEYS` | the `label:hash` entries from 3b, comma-separated |
| `SESSION_SECRET` | output of `openssl rand -hex 32` (signs the web page's session cookie) |
| `MCP_ALLOWED_HOSTS` | leave empty here; only for a local MCP client in another Docker container (e.g. `172.24.65.98:*`) |
| `RECAPTCHA_SITE_KEY` / `RECAPTCHA_SECRET_KEY` | the reCAPTCHA v3 keys from 3c (anti-spam for the web page) |

Copy the values by hand from your local `.env`; don't send the file through chat or email.
Check that nothing secret is printed: `grep -c "=" .env` shows only a count.

### 3b. API keys (who may call the REST API and `/mcp`)

With `REQUIRE_API_KEY=true`, `POST /api/check` and `/mcp` answer `401` unless the caller sends
`Authorization: Bearer <key>` (or `X-API-Key: <key>`). The web page doesn't need a key: it gets a
short-lived signed cookie from `/api/session`, which is accepted only on requests from the page's
own origin. That cookie only stops other websites: a script can fetch it too, so on the web path
`REQUIRE_API_KEY=true` stops scripts only when reCAPTCHA (3c) is on as well. Read-only routes (`/r/{id}`, `/api/receipts/{id}`, `/api/status`, `/api/log`, …)
stay open.

Create one key per caller **on your own machine** (any clone of the repo works):

```bash
make api-key LABEL=judges
#   API key (shown once; give it to the caller, keep it out of git): rk_…
#   Add this entry to API_KEYS in the server's .env (comma-separate several):
#   judges:3f9a…
```

- Give the `rk_…` key to that caller privately (for the judges: the submission form, never
  the public README). It can't be shown again; if it's lost, make a new one.
- Put only the `judges:3f9a…` line in the host's `API_KEYS`. The server stores hashes, not keys.
- **Revoke** a key: remove its entry from `API_KEYS`, then `docker compose up -d web`.
- Each key has its own rate limit (`API_RATE_LIMIT_PER_MIN`); the web page is limited per IP.

### 3c. reCAPTCHA v3 (anti-spam for the web page)

The session cookie stops other sites, not scripts. reCAPTCHA v3 makes each check from the web page
carry a fresh, invisible Google token, so a script can't spend your credits through the page.
API-key callers skip it.

1. Open https://www.google.com/recaptcha/admin/create (sign in with a Google account).
2. Label `Receipts`, type **Score based (v3)**, domains: your domain (e.g.
   `factcheck.appvibekit.com`) and `localhost`. Submit.
3. Copy the **site key** into `RECAPTCHA_SITE_KEY` and the **secret key** into
   `RECAPTCHA_SECRET_KEY` in the host's `.env` (the secret key never goes in git or chat).
4. `docker compose up -d web`. Check: `curl -s $B/api/status` shows `"recaptcha_site_key": "6L…"`.

Leave both empty to turn it off. `RECAPTCHA_MIN_SCORE` (default `0.5`) is the score a check needs;
lower it (e.g. `0.3`) if real visitors get "We couldn't confirm this check came from a person". If
Google can't be reached (network error, timeout, 5xx), checks are allowed (and logged as
`reCAPTCHA verify unreachable` or `reCAPTCHA verify gave HTTP …`). A 4xx that isn't JSON (e.g. an
egress proxy's `407`) is refused as `bad_answer`: if every check gets the "couldn't confirm"
message, look for that in the log and let the host reach `www.google.com` directly. Every refused check is logged as `reCAPTCHA refused a check:
<reason> <Google's answer>` (`docker compose logs web | grep reCAPTCHA`); the token and secret are
never logged.

reCAPTCHA protects only the web page. `POST /api/check` with an API key and `/mcp` never need a
token, so keep `REQUIRE_API_KEY=true` (step 3): with it off, a script can skip reCAPTCHA by calling
`/mcp`.

## 4. Build the image and run a mock-mode smoke test

```bash
cd ~/receipts
sudo apt install -y curl              # if missing
bash tests/smoke/docker_smoke.sh
```

Every line should say `ok`. It builds the image and runs it in mock mode on port 18000: no keys,
no credits. (The host needs only Docker and curl; no Python, uv or make.)

## 5. Fill the history (2013–2025) and the all-time highs

The app falls back on its own database for anything Basic can't fetch: daily history older than a
year, and all-time highs after 10 Dec. A fresh host has none of it. Pick **one** way to fill it,
**before 1 Dec 00:00 UTC** (November's credits; December's are tight, step 9).

**All-time highs need nothing extra:** the `harvest` service (step 7) saves the top 1,000 every
hour, and the app always uses the newest sweep.

### 5A. Fetch it again on the host (the way to go with a fresh database)

Run these after step 7, while everything is up (the jobs share the database safely). The history
job skips coins it already has, so you can run it again if the SSH session drops.

```bash
cd ~/receipts

# 1. Dry run: prints the estimate and fetches nothing (the coin list costs 0 credits)
docker compose exec web python -m receipts.harvest history --top 100 --max-credits 0
#   history: 100 coins; estimate: <N> + 47 (global) = <total> credits
#   history: estimate <total> credits > --max-credits 0; nothing fetched

# 2. The real run (a few minutes; one call per coin, then one for global metrics)
docker compose exec web python -m receipts.harvest history --top 100 --max-credits 3000
#   history: saved <rows>, credits <total>
```

| `--top` | Coins | Credits (about) | Database |
|---|---|---|---|
| 50 | what the local run did on 28 Nov | 1,076 | ~85 MB |
| **100 (suggested)** | + the next 50 (most are younger, so cheaper) | ~1,800 | ~120 MB |
| 200 | wider; rarely needed for claims | ~3,000 (raise `--max-credits`) | ~180 MB |

The numbers for 100 and 200 are estimates; the dry run prints the exact figure for today's list.
Exit code 1 with `history <SYMBOL>: ...` lines means some coins failed (e.g. a rate limit): run the
same command again; it fetches only what's missing.

### 5B. Or copy your local database (if you can move an 85 MB file to the host)

Do it before step 7, in one sitting:

**On your machine: stop the local jobs** (the local ATH sweep, any `make snapshot`, any
`make bot`), then make a clean single-file copy (safe even with WAL files around):

```bash
cd <your local repo>
uv run python -c "import sqlite3; s=sqlite3.connect('data/receipts.db'); d=sqlite3.connect('data/receipts-deploy.db'); s.backup(d); d.close(); print('ok')"
gzip -k data/receipts-deploy.db               # ~9 MB
scp data/receipts-deploy.db.gz <user>@<host>:~/receipts/
```

**On the host: put it into the Docker volume** (stop the services first if they already run):

```bash
cd ~/receipts
docker compose --profile live --profile harvest down          # never with -v
gunzip receipts-deploy.db.gz
docker compose --profile live --profile harvest create --build   # image + volume, starts nothing
docker volume ls | grep receipts-data                        # → receipts_receipts-data
docker run --rm -v receipts_receipts-data:/data -v "$PWD":/src alpine sh -c \
  'cp /src/receipts-deploy.db /data/receipts.db && rm -f /data/receipts.db-wal /data/receipts.db-shm && chown 10001:10001 /data/receipts.db && ls -la /data'
rm receipts-deploy.db
```

The `chown 10001` matters: the app runs as the non-root user `receipts` (uid 10001) and must be
able to write the file. If the volume has another name, the code folder isn't `~/receipts`.

## 6. HTTPS in front of the app (nginx)

The app listens on `127.0.0.1:8000` only; nginx serves the public HTTPS and passes requests on.
Replace `<domain>` with your public name (e.g. `factcheck.<your-domain>`).

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo tee /etc/nginx/sites-available/receipts >/dev/null <<'EOF'
server {
    listen 80;
    listen [::]:80;
    server_name <domain>;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;                    # /mcp only accepts the BASE_URL host
        proxy_set_header X-Forwarded-For $remote_addr;  # one value: the per-IP rate limit
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;                            # /mcp streams (text/event-stream)
        proxy_read_timeout 120s;                        # a check can take ~30 s (the LLM)
    }
}
EOF
sudo ln -sf /etc/nginx/sites-available/receipts /etc/nginx/sites-enabled/receipts
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <domain> --redirect             # certificate + http → https, renews itself
```

Open ports 80 and 443 in the host's firewall; port 8000 stays private because `.env` binds it to
`127.0.0.1`. Use `$remote_addr`, not `$proxy_add_x_forwarded_for`: the latter keeps whatever
`X-Forwarded-For` the visitor sent.

### 6b. If Cloudflare is in front (DNS record with the orange cloud)

Pick one:

- **DNS only (grey cloud), simplest.** nginx sees each visitor's real IP; nothing else to do.
- **Keep the proxy (orange cloud).** Then nginx sees Cloudflare's IPs, and every visitor behind
  the same Cloudflare location shares one rate limit. Tell nginx to trust Cloudflare's header,
  only when the request really comes from Cloudflare:

  ```bash
  { for ip in $(curl -fsS https://www.cloudflare.com/ips-v4) $(curl -fsS https://www.cloudflare.com/ips-v6); do
      echo "set_real_ip_from $ip;"; done
    echo "real_ip_header CF-Connecting-IP;"; } | sudo tee /etc/nginx/conf.d/cloudflare-realip.conf
  sudo nginx -t && sudo systemctl reload nginx
  ```

  In Cloudflare → SSL/TLS, set the mode to **Full (strict)** (with "Flexible", nginx's
  http → https redirect loops). Cloudflare's own timeout (100 s) is above a check's ~30 s.

Check: send two checks from your phone on mobile data, then
`docker compose logs --tail 20 web`: the client address must be your phone's IP, not a
Cloudflare one (`104.`, `172.64–71.`, `162.158.` …).

## 7. Start everything

```bash
cd ~/receipts
docker compose --profile live --profile harvest up -d --build
docker compose --profile live --profile harvest ps
```

Expect `web` (healthy), `snapshot`, `bot`, `harvest`, all `Up`. With a fresh database, now
run step 5A. All four restart by themselves
after a crash or a host reboot (`restart: unless-stopped`).

**Only one bot may poll the token**: if the `bot` log says `Conflict`, a local `make bot` is
still running somewhere. Stop it.

## 8. Check that it works (5 minutes)

```bash
B=https://receipts.<your-domain>

curl -s $B/api/status
#   "plan": "startup" (read from CMC; "basic" after 10 Dec), "mock_mode": false,
#   "snapshot_coverage": {"from": "2013-04-28...", "to": "<today>..."}
#   ("from" = the oldest saved data; it stays at today until step 5 is done)

curl -s -o /dev/null -w '%{http_code}\n' $B/api/check -H 'content-type: application/json' \
  -d '{"text": "BTC at $90K."}'
#   401 (no API key: REQUIRE_API_KEY works)
#   (with reCAPTCHA on, a check from the web page without a token gets 403: open $B and check a
#   sample instead; it must work with no message)

read -rs RECEIPTS_KEY   # paste a key from step 3b; it isn't echoed or saved in the history
curl -s $B/api/check -H "Authorization: Bearer $RECEIPTS_KEY" -H 'content-type: application/json' \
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
- MCP: point the MCP Inspector or LibreChat at `$B/mcp` with the header
  `Authorization: Bearer <key>` (README, "From an AI agent"). Without it you get 401.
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
| `401 An API key is required` | REST or `/mcp` call without a valid key: send `Authorization: Bearer <key>`; check that its `label:hash` is in `API_KEYS` and that `web` was restarted after the edit (3b). |
| the web page says "An API key is required" | the page's request didn't look same-origin: `BASE_URL` must be exactly the address in the browser (`https://…`, no path), and nginx must pass the `Origin` header unchanged. |
| the web page says "We couldn't confirm this check came from a person" on every check | reCAPTCHA refused the token. `docker compose logs web \| grep 'reCAPTCHA refused'` says why: `invalid` with `error-codes=['invalid-input-secret']` (secret key wrong or swapped with the site key), `wrong_host` with the `hostname` Google saw (`BASE_URL`'s host isn't the address in the browser; locally open `localhost`, not `127.0.0.1`), `wrong_action`/`low_score` (key not type v3, or lower `RECAPTCHA_MIN_SCORE`), or the domain isn't in the reCAPTCHA admin's list. Fix and `up -d web` (3c). |
| the web page says "reCAPTCHA couldn't load" | the visitor's browser blocks google.com/recaptcha (ad blocker, network). The check isn't sent; they allow the site, or use the API with a key. |
| every check says "Can't check (plan)" | `CMC_API_KEY` wrong or missing; `/api/status` shows `last_plan_error`. |
| checks are refused with "credit budget" | the day reached `DAILY_CREDIT_BUDGET`; it resets at 00:00 UTC (step 9). |
| bot log: `Conflict: terminated by other getUpdates` | a second bot is polling the token; stop the local one. |
| `sqlite3.OperationalError: attempt to write a readonly database` | the copied DB isn't owned by uid 10001; redo the `chown` in step 5B. |
| `/api/status` `snapshot_coverage.from` is today, not 2013 | the history isn't filled: run step 5A (or 5B). |
| `502 Bad Gateway` | `web` isn't up: `docker compose ps`, `docker compose logs --tail 30 web`. |
| `504 Gateway Time-out` on a check | `proxy_read_timeout` missing in the nginx site (step 6); a check can take ~30 s. |
| "too many redirects" behind Cloudflare | Cloudflare SSL/TLS mode is "Flexible"; set **Full (strict)** (step 6b). |
| every visitor gets "too many checks" at once | Cloudflare proxies and nginx doesn't trust its header: step 6b. |
| disk full | `df -h`; `docker system prune` (without `--volumes`). |

When it's all green, reply to Claude with: "T3.5 done, URL: https://receipts.<your-domain>".
Claude then runs T3.6, the post-deploy smoke test against that URL.
