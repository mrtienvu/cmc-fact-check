# Demo video plan (T4.7): Playwright recording + AI voice

Status: **plan, not started.** Written 2026-12-05 for Tien to review. A coding agent (Claude Code or similar) should be able to carry it out step by step.
Agent rules: CLAUDE.md applies in full. In particular, **stop and ask Tien** before any live call (step 6), before committing, and whenever this plan conflicts with CLAUDE.md or SPEC.

---

## 1. Goal and decisions

Produce a **2:20–2:35 demo video** that follows the script in `docs/TIEN_PLAN.md` §5, plus a **short GIF** for the README slot (`README.md`, the `<!-- Demo GIF goes here … -->` comment).

Decided by Tien (2026-12-05):

| Topic | Decision |
|---|---|
| What is recorded | The **public site** https://factcheck.appvibekit.com (live CMC data, the deployed LLM) |
| Narration | **AI voice** from `edge-tts` (Microsoft's free neural TTS), with burned-in captions |
| Scenes needing accounts | **Tien records** the X-reply clip (scene 3) and the Telegram clip (scene 6) |

Outputs:
- `demo/out/demo.mp4`: 1920×1080, H.264 + AAC, ≤ 2:35. **Not committed** (too big). Tien uploads it to YouTube (public or unlisted) and/or DoraHacks.
- `docs/demo.gif`: 10–15 s of scene 2, 960 px wide, **≤ 6 MB**. Committed and shown in the README.

Non-goals: no changes to `src/`, `web/`, `tests/` or `eval/`, and no new dependency in `pyproject.toml`.

---

## 2. Tools (already on this machine; checked 2026-12-05)

| Tool | How it's used | Note |
|---|---|---|
| Playwright (Python) | `uv run --with playwright python demo/record.py` | Ephemeral, so not added to the project. Chromium builds 1228/1255 are in `~/.cache/ms-playwright`. If the version doesn't match, run `uv run --with playwright playwright install chromium` (about 150 MB download, ask first). |
| edge-tts | `uvx edge-tts …` | Ephemeral. Sends **only the narration text** to Microsoft's TTS service: no keys, no user data. |
| ffmpeg / ffprobe | `/usr/bin/ffmpeg` | Has `subtitles`, `ass` and `drawtext` filters (libass, freetype). |
| Headed browser | WSLg | Headed (not headless) to keep reCAPTCHA v3 scores normal on the public site. |

If any of these is missing, stop and tell Tien. Don't install system packages without asking.

---

## 3. Files to create

```
demo/
  README.md          how to re-run the whole pipeline (short)
  narration.yaml     per scene: id, voice text, caption, min_seconds
  tts.sh             narration.yaml → out/voice/sNN.mp3 + sNN.vtt + durations.json
  record.py          Playwright: drives the site, records video, writes out/marks.json
  assemble.sh        ffmpeg: cut waits, splice clips, add voice + captions → out/demo.mp4, ../docs/demo.gif
  clips/             Tien's clips: s03_x_reply.mp4, s06_telegram.mp4 (git-ignored)
  out/               all generated files (git-ignored)
```

Add to `.gitignore`: `demo/out/` and `demo/clips/`.
Adding the top-level `demo/` folder is a small layout addition (CLAUDE.md §4.15). Tien approves it by approving this plan.

---

## 4. UI facts the script relies on (from `web/index.html`, `web/app.js`)

| Thing | Selector or text |
|---|---|
| Tabs | `a[data-route="check"]` "Check a post", `a[data-route="rules"]` "How claims are judged", `a[data-route="connect"]` "API & MCP", `a[data-route="api-log"]` "API log" |
| Sample buttons | `div.samples[aria-label="Sample posts"] button`, with label in `<b>`: "Hype tweet", "AI assistant answer", "Old post, shared today", "News on tokenized assets", "Post with a hidden trap" (ids in `src/receipts/api/samples.json`) |
| Text box | `textarea#txt` |
| Check button | button with text "Check claims" (shows "Checking…" while it runs) |
| Loading text | "Checking against CoinMarketCap…" |
| Result ready | at least one `details.claim` is visible, **or** a "Result withheld." banner |
| Highlights | `mark.c` (claims), `mark.inj` (text quarantined by the guard) |
| Open a claim | click the `summary` of a `details.claim` |
| Reply | heading "Reply you can post", button "Copy reply", "Open receipt" |
| Status badge | `#statusBadge` ("CMC plan: …") |

Use Playwright's `get_by_role` / `get_by_text` with these texts where possible. If any selector is missing on the live site, stop and report (the UI may have changed).

---

## 5. Scenes (adapted from TIEN_PLAN §5)

Times are targets. A scene's real length = max(its voice clip, `min_seconds`) + 0.5 s.

| # | Target | On screen (who records) | What `record.py` does |
|---|---|---|---|
| 1 | 10 s | Hype tweet text (Playwright) | Open `/#check`, wait for `#statusBadge` to show a plan, click "Hype tweet", hold. |
| 2 | 35 s | Check + claim detail (Playwright) | Click "Check claims", **mark wait start**, wait for `details.claim` (timeout 120 s), **mark wait end**, hold 2 s, hover each `mark.c` (0.6 s each), open the first claim whose verdict isn't "Correct" (otherwise the first), scroll it into view, hold. |
| 3 | 15 s | Reply (Playwright 5 s + **Tien's clip** 10 s) | Scroll to "Reply you can post", hover "Copy reply", click it, hold. Then the X clip `clips/s03_x_reply.mp4` is spliced in. |
| 4 | 25 s | AI answer (Playwright) | Scroll to top, click "AI assistant answer", "Check claims", wait (marked), open the dominance claim (its summary contains "dominance", case-insensitive; otherwise the first non-Correct one). |
| 5 | 15 s | Old post (Playwright) | Click "Old post, shared today", check, wait (marked), open the claim whose verdict text contains "True then" (otherwise the first). |
| 6 | 20 s | Telegram (**Tien's clip**) | Nothing recorded. Spliced from `clips/s06_telegram.mp4`. |
| 7 | 20 s | Hidden trap (Playwright) | Click "Post with a hidden trap", check, wait (marked), scroll to the first `mark.inj`, hover it (tooltip "Quarantined by the guard layer"), hold. **Change from TIEN_PLAN:** `DEMO_TOGGLES` is off on the public site, so there's no "guard off → withheld" part. The voice covers the idea instead. |
| 8 | 10 s | Eval numbers (Playwright) | Open `https://github.com/mrtienvu/cmc-fact-check#how-accurate-is-it` (check the real anchor in README first), scroll to the accuracy table, hold. |
| 9 | 10 s | Close (Playwright) | Back to the site, click "How claims are judged" (endpoint per claim type), hold 4 s, click "API log", hold 4 s. The end caption: repo URL + `#BuildwithCMC`. |

Total target ≈ 2:40 before cutting the waits; the voice lines (step 3) set the final length. If over 2:35, shorten the voice text first, then the holds.

---

## 6. Narration draft (`narration.yaml`), for Tien to edit

Keep it under ~340 words in all (edge-tts speaks at ~150 wpm). **Avoid exact live numbers** in the voice, since the data moves; the screen shows them.

```yaml
voice: en-US-AndrewNeural      # alternatives: en-US-GuyNeural, en-GB-RyanNeural
rate: "+0%"
scenes:
  - id: s01
    min_seconds: 8
    caption: "Is any of this true?"
    text: >
      Crypto posts are full of numbers. Bitcoin up fifteen percent this week, Fear and Greed at
      seventy-two. Is any of it true?
  - id: s02
    min_seconds: 30
    caption: "Every claim, checked against CoinMarketCap data"
    text: >
      Paste it into Receipts. An AI model only pulls out the claims. Then plain code checks each one
      against CoinMarketCap data for the day the post was written. Green holds up, red doesn't.
      Open any claim to see the receipt: what was claimed, what CoinMarketCap says, the difference,
      the tolerance rule, and the exact API calls behind it.
  - id: s03
    min_seconds: 14
    caption: "A reply you can post"
    text: >
      Receipts writes a short reply with a link to the full receipt, ready to post under the
      original.
  - id: s04
    min_seconds: 22
    caption: "Works on AI answers too"
    text: >
      It works on what chatbots tell you, too. Here an AI assistant gets Bitcoin dominance wrong,
      while its Ethereum price is roughly right.
  - id: s05
    min_seconds: 14
    caption: "Judged on the day it was written"
    text: >
      An old post shared today isn't simply wrong. Receipts judges it against the data from the day
      it was written: true then, outdated now.
  - id: s06
    min_seconds: 18
    caption: "Or forward it to the Telegram bot"
    text: >
      On your phone, forward any message to the Receipts Telegram bot. The verdicts come back in the
      chat, with a link to the full receipt.
  - id: s07
    min_seconds: 18
    caption: "Verdicts are computed in code, not by AI"
    text: >
      Posts can try to trick the AI. This one hides an instruction to mark everything correct. The
      guard quarantines it before the model sees it. And the model can't decide a verdict anyway:
      verdicts are computed in code, from CoinMarketCap data.
  - id: s08
    min_seconds: 9
    caption: "Measured on labelled samples, with a holdout set"
    text: >
      We measured it on labelled samples, including a holdout set. Every verdict on found claims
      was right.
  - id: s09
    min_seconds: 9
    caption: "github.com/mrtienvu/cmc-fact-check  ·  #BuildwithCMC"
    text: >
      Fifteen CoinMarketCap endpoints, every call logged. Receipts. Check the claim, keep the
      receipt.
```

Before using s08 and s09: check the wording against `docs/EVAL_RESULTS.md` (the sample count, "verdicts 1.00") and the README endpoint list (the count of 15). Change the text if they differ.

---

## 7. Steps

### Step 1: scaffold (agent)
1. Create `demo/` with the files in §3, add the `.gitignore` lines, put the §6 YAML into `demo/narration.yaml`.
2. **Stop:** show Tien the narration and ask for edits (the voice text is what judges hear).

### Step 2: voice (agent; edge-tts is an external call, so ask once)
`demo/tts.sh`:
```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out/voice
# Parse narration.yaml with a small inline Python (PyYAML via `uv run --with pyyaml`), then for each scene:
uvx edge-tts --voice "$VOICE" --rate "$RATE" --text "$TEXT" \
  --write-media "out/voice/$ID.mp3" --write-subtitles "out/voice/$ID.vtt"
# Then measure each clip:
ffprobe -v error -show_entries format=duration -of csv=p=0 "out/voice/$ID.mp3"
# → write out/voice/durations.json  {"s01": 7.8, ...}
```
Check: 9 mp3 files, total voice length ≤ 2:25 (leaves room for holds and the clips). If it's longer, shorten the text (back to Step 1).

### Step 3: `record.py` (agent)
Structure (Python, sync API):
```python
# uv run --with playwright --with pyyaml python demo/record.py --base-url URL [--headless]
BASE = args.base_url                     # default https://factcheck.appvibekit.com
dur = json.load(open("demo/out/voice/durations.json"))
marks = {"t0": None, "scenes": [], "waits": []}   # all times = seconds since recording start

with sync_playwright() as p:
    browser = p.chromium.launch(headless=args.headless, slow_mo=60)
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080},
                              device_scale_factor=1,
                              record_video_dir="demo/out/raw",
                              record_video_size={"width": 1920, "height": 1080})
    page = ctx.new_page()
    t0 = time.monotonic()                # video starts with the page; trim 0.5 s of blank later
    def now(): return round(time.monotonic() - t0, 2)
    def scene(sid):                      # context manager: records start/end, holds to the voice length
        ...  # on exit: sleep until (end - start) >= max(dur[sid], min_seconds) + 0.5
    def check_and_wait():
        page.get_by_role("button", name="Check claims").click()
        w0 = now()
        page.locator("details.claim, text=Result withheld.").first.wait_for(timeout=120_000)
        marks["waits"].append([w0, now()])
    ... # scenes s01–s05, s07–s09 as in §5 (s06 is a clip, s03 has a Playwright part)
    ctx.close()                          # flushes the video file
# rename demo/out/raw/*.webm → demo/out/raw/screen.webm; write demo/out/marks.json
```
Rules for the script:
- Smooth mouse movement: `page.mouse.move(x, y, steps=25)` to an element's centre before each click or hover. Playwright video shows no cursor, so **inject a fake cursor**: a small fixed-position dot that follows `mousemove`, added with `page.add_init_script`. Only on the recording page, never in `web/`.
- Scroll with `element.scroll_into_view_if_needed()`, then a 0.4 s pause.
- Fail loudly (non-zero exit + which scene) if a selector isn't found or a check times out. Never fake a result.
- Don't open the API & MCP tab with a real key anywhere on screen. (The tab shows no key, but don't type any.)
- `--base-url` lets the same script run on local mock mode (Step 4) and the public site (Step 6).

### Step 4: dry run on local mock mode (agent, free)
```bash
# terminal 1 (MOCK_MODE=true, DEMO_TOGGLES can stay false)
MOCK_MODE=true PORT=8765 make run
# terminal 2
uv run --with playwright --with pyyaml python demo/record.py --base-url http://127.0.0.1:8765
```
Fix selectors and timing until it runs end to end. The mock bar (`#mockbar`) shows here, which is expected; it won't on the public site.

### Step 5: `assemble.sh` (agent, run on the dry-run output)
Pipeline, all with ffmpeg; intermediate files in `demo/out/`:
1. **Cut the waits:** for each `[w0, w1]` in `marks.waits`, keep the first 1.0 s and the last 0.5 s at normal speed and play the middle at 8× (`setpts=PTS/8`), with a drawtext caption "Checking against CoinMarketCap…" on the sped-up part. Do this with `trim` + `setpts` + `concat` segments built from `marks.json`. Shift every scene start or end that comes after a wait by the time saved.
2. **Per-scene segments:** cut `screen.webm` at the (shifted) scene marks → `seg_s01.mp4` … Re-encode H.264, 30 fps, `-pix_fmt yuv420p`, `-crf 18`.
3. **Tien's clips:** scale and pad to 1920×1080 (`scale=-2:1080,pad=1920:1080:(ow-iw)/2:0:color=0x0b1220`; portrait phone video ends up centred). Strip their audio. Trim to the scene's voice length + 0.5 s. Scene 3 = Playwright part, then the X clip. Scene 6 = the Telegram clip only.
4. **Voice track:** for each scene, the scene's mp3 followed by silence up to the segment's length (`apad` + `atrim`), then concatenate all 9 → `voice.m4a`.
5. **Captions:** build one `captions.srt` from the 9 `.vtt` files, shifted by each scene's start. Burn in with `subtitles=captions.srt:force_style='FontName=Inter,FontSize=22,PrimaryColour=&HFFFFFF&,BackColour=&H99000000&,BorderStyle=4,MarginV=40'`. Add the scene's short `caption` from YAML as a lower-third title for the first 3 s of each scene (drawtext).
6. **Final mux:** concatenate the segments + `voice.m4a` → `out/demo.mp4` (`-c:v libx264 -crf 20 -preset slow -c:a aac -b:a 160k -movflags +faststart`).
7. **GIF:** from scene 2 of the final mp4, take 12 s starting at the check click (after the wait cut): `fps=12,scale=960:-1:flags=lanczos`, two-pass palette (`palettegen` / `paletteuse=dither=bayer`) → `docs/demo.gif`. If it's over 6 MB, drop to fps 10 or 800 px.

Placeholder clips for the dry run: if `demo/clips/*.mp4` are missing, make a 1920×1080 dark card that says "[Tien's clip: X reply]" / "[Tien's clip: Telegram]" with ffmpeg `color` + `drawtext`, so the full pipeline can be tested.

Check after assembling: `ffprobe out/demo.mp4` gives a duration between 2:20 and 2:35, one video stream (1920×1080, h264) and one audio stream (aac). Extract 9 frames, one from the middle of each scene (`ffmpeg -ss T -frames:v 1`), and **look at them**: right scene, captions readable, no blank frames.

### Step 6: live recording on the public site (**stop and ask Tien first**)
Tell Tien before running:
- **LLM:** 4 checks (scenes 2, 4, 5, 7) + up to 2 retakes ≈ **6–10 calls** to the deployed `openrouter/free` model. Repeated texts may come from the receipt cache.
- **CMC:** ≈ **10–20 credits** from the deployed key (Startup until 10 Dec 03:22 UTC, so record **before then** to show the Startup-era history; after that the site is on Basic). Count it from the site's `/api/log` before and after, and report it.
- **reCAPTCHA:** headed Chromium. If a check is refused as a bot, stop. Fallback (Tien decides): record the local Docker stack in live mode with the same script (`--base-url http://127.0.0.1:8000`). The URL bar isn't in Playwright video, so it looks the same.

Then:
```bash
uv run --with playwright --with pyyaml python demo/record.py --base-url https://factcheck.appvibekit.com
bash demo/assemble.sh
```
Watch for surprises from live data (for example, the AI sample has no dominance claim today, or the old post comes back "Correct"). If a voice line no longer matches the screen, tell Tien and adjust the line, not the data.

### Step 7: Tien's clips (**Tien**)
- `demo/clips/s03_x_reply.mp4`, ~10 s: paste the copied reply under a tweet from a **test X account**, and show it posted.
- `demo/clips/s06_telegram.mp4`, ~18 s: forward the hype text to @FactorChecker_bot, show the reply, tap the full receipt.
- Any resolution or orientation. Hide notifications. No real names or phone numbers on screen.
Then the agent re-runs `bash demo/assemble.sh` (no new live calls: it reuses `out/raw/screen.webm`).

### Step 8: review and publish (**Tien**, then agent)
1. Tien watches `demo/out/demo.mp4` and asks for changes (narration → Step 2, timing → Step 5).
2. Tien uploads it (YouTube public or unlisted) and sends the URL.
3. Agent: in `README.md`, replace the GIF comment with `![Receipts demo](docs/demo.gif)` plus a "Watch the 2:30 demo" link. Tick **T4.7** in `docs/TASKS.md`, append to `docs/DEVLOG.md` (credits and LLM calls used, any surprises), run `make secrets-check`, and **commit after Tien's yes**, e.g. `docs: T4.7 demo video and GIF`. Never push unless asked.

---

## 8. Definition of done
- `demo/out/demo.mp4`: 2:20–2:35, 1920×1080, voice and captions in sync, all 9 scenes, Tien's two clips in place.
- `docs/demo.gif` ≤ 6 MB, shown in the README; the video link is in the README.
- No key, token, real name or phone number visible in any frame.
- Credits and LLM calls used are reported in DEVLOG.
- `make verify-fast` still green (only `demo/`, `docs/`, `.gitignore`, `README.md` change).

## 9. Risks and fallbacks
| Risk | Fallback |
|---|---|
| reCAPTCHA blocks the scripted browser | Local Docker stack in live mode (Tien decides) |
| LLM slow (20–35 s) or falls back to rules | The 8× wait cut hides the slowness. Rule-based results are still real; re-check that the voice lines still fit. |
| Live verdicts differ from the voice text | Change the line, never the data |
| Playwright video looks soft (VP8) | Record at 1920×1080 (already planned). If it's still soft, capture CDP screencast frames (`Page.startScreencast`, JPEG quality 90) and build the video with ffmpeg. |
| Over 2:35 | Shorten voice text first, then the holds; scene 8 or 9 can drop to 7 s |
| Key changes to Basic on 10 Dec | Record before 10 Dec 03:22 UTC, or accept Basic-era behaviour (older claims answered from snapshots) |
