// Receipts web UI: the prototype's "Check a post" view on the real API (SPEC §10, T3.1).
// Every string from the user or the API is set with textContent (h() never parses HTML).

import {
  CHECK_TIMEOUT_MS,
  MAX_TEXT_CHARS,
  STAGES,
  VERDICTS,
  charCounter,
  dataNotices,
  runningStages,
  textLength,
  todayUTC,
  statusBadge,
  VERDICT_ORDER,
  TYPE_LABEL,
  fmtDate,
  fmtTime,
  receiptMarkdown,
  replyText,
  scoreTiles,
  segments,
  traceStages,
  checkCallIds,
  parseRoute,
} from "./lib.js";
import { $, LOG_LIMIT, api, copyTo, h, pill, setLogCount } from "./dom.js";
import { renderConnect, renderLog, renderRules } from "./views.js";

const S = {
  samples: [],
  sample: null,
  text: "",
  date: "",
  running: false,
  startedAt: 0,
  receipt: null,
  error: null,
  notice: null, // a hint before sending (empty or too-long text), shown in blue
  sel: null,
  open: new Set(), // claim cards the user opened; kept open across repaints
  status: null,
  guardOn: true,
};

const TIMEOUT_MSG =
  `This check took longer than ${CHECK_TIMEOUT_MS / 1000} seconds, so it was stopped. ` +
  "CoinMarketCap or the AI model may be slow right now; try again in a minute.";
const SESSION_TIMEOUT_MS = 10000;
const SESSION_TIMEOUT_MSG = "Couldn't reach the Receipts server. Check your connection and try again.";
const fmtN = (n) => n.toLocaleString("en-US");

// ------------------------------------------------------------------ reCAPTCHA v3 (T2.14)
// On only when /api/status gives a site key. One fresh token per check (tokens are single-use).
let recaptcha = null; // { key, ready: Promise } once the script is requested

function loadRecaptcha(key) {
  const ready = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = `https://www.google.com/recaptcha/api.js?render=${encodeURIComponent(key)}`;
    s.async = true;
    s.onload = () => window.grecaptcha.ready(resolve);
    s.onerror = reject; // blocked (ad blocker, offline): checkRequest shows RECAPTCHA_BLOCKED
    document.head.append(s);
  });
  ready.catch(() => {});
  recaptcha = { key, ready };
}

const RECAPTCHA_BLOCKED =
  "reCAPTCHA couldn't load, so this check wasn't sent. Allow google.com/recaptcha for this site " +
  "(ad blocker, network), then try again. Scripts can use the API with a key instead.";

/** `promise`, or a rejection after `ms`; the timer is always cleared. */
async function within(promise, ms) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("timeout")), ms);
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

async function recaptchaToken() {
  if (!recaptcha) return null;
  try {
    await within(recaptcha.ready, 10000);
    return await within(window.grecaptcha.execute(recaptcha.key, { action: "check" }), 10000);
  } catch {
    return null;
  }
}

/** The POST /api/check request, with a fresh reCAPTCHA token when it is on. */
async function checkRequest(payload) {
  const headers = { "Content-Type": "application/json" };
  const token = await recaptchaToken();
  if (token) headers["X-Recaptcha-Token"] = token;
  else if (recaptcha) throw new Error(RECAPTCHA_BLOCKED); // the server would only answer 403
  return { method: "POST", headers, body: JSON.stringify(payload) };
}

/** Clear the last result; `notice` explains why nothing was sent. */
function resetResult(notice = null) {
  S.receipt = null;
  S.error = null;
  S.notice = notice;
  S.sel = null;
  S.open = new Set();
}

async function runCheck() {
  if (S.running) return;
  const n = textLength(S.text);
  if (!S.text.trim()) {
    resetResult("Paste a post, an AI answer or an article first, or pick a sample above.");
    paintCheck();
    return;
  }
  if (n > MAX_TEXT_CHARS) {
    resetResult(`This text has ${fmtN(n)} characters; Receipts checks up to ${fmtN(MAX_TEXT_CHARS)} at a time. Shorten it, or check it in parts.`);
    paintCheck();
    return;
  }
  resetResult();
  S.running = true;
  S.startedAt = Date.now();
  paintCheck();
  const tick = setInterval(paintProgress, 250);
  let timer;
  let aborted = false; // the current attempt ran out of time
  const sample = S.samples.find((s) => s.id === S.sample && s.text === S.text);
  const payload = { text: S.text, source: sample ? sample.author : "web" };
  if (S.date) payload.written_at = S.date;
  if (!S.guardOn) payload.guard = false; // only offered when the server has DEMO_TOGGLES on
  // One attempt: a fresh token first (Google can take a few seconds, and tokens are single-use),
  // then the 60 s clock starts, so a slow reCAPTCHA never eats the server's time.
  const send = async () => {
    const req = await checkRequest(payload);
    const ctrl = new AbortController();
    clearTimeout(timer);
    aborted = false;
    timer = setTimeout(() => {
      aborted = true;
      ctrl.abort();
    }, CHECK_TIMEOUT_MS);
    return api("/api/check", { ...req, signal: ctrl.signal });
  };
  try {
    try {
      S.receipt = await send();
    } catch (err) {
      if (err.status !== 401) throw err;
      clearTimeout(timer); // the renewal is not part of the check's 60 s
      // the UI session expired or the server restarted: renew once, then a new attempt
      await api("/api/session", { signal: AbortSignal.timeout(SESSION_TIMEOUT_MS) });
      S.receipt = await send();
    }
  } catch (err) {
    if (aborted) S.error = TIMEOUT_MSG;
    else if (err.name === "TimeoutError") S.error = SESSION_TIMEOUT_MSG; // the renewal hung
    else S.error = err.message;
  } finally {
    clearTimeout(timer);
    clearInterval(tick);
    S.running = false;
    paintCheck();
  }
  if (S.receipt) {
    refreshLogCount();
    scrollToResults();
  }
}

/** On a phone the results start below the fold: bring them up (under the header if it sticks). */
function scrollToResults() {
  if (!window.matchMedia("(max-width: 760px)").matches) return;
  const header = document.querySelector("header.top");
  const covered = header && getComputedStyle(header).position === "sticky" ? header.offsetHeight : 0;
  const top = $("#out").getBoundingClientRect().top + window.scrollY - covered - 8;
  window.scrollTo({ top, behavior: "smooth" });
}

function refreshLogCount() {
  api(`/api/log?limit=${LOG_LIMIT}`)
    .then((rows) => setLogCount(rows.length))
    .catch(() => {});
}

// ------------------------------------------------------------------ check view

/** Google's required wording when its badge is hidden. */
function recaptchaNote() {
  const link = (href, text) => h("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);
  return h(
    "p",
    { class: "muted recaptcha-note" },
    "This site is protected by reCAPTCHA and the Google ",
    link("https://policies.google.com/privacy", "Privacy Policy"),
    " and ",
    link("https://policies.google.com/terms", "Terms of Service"),
    " apply.",
  );
}

function pickSample(s) {
  if (S.running) return;
  S.sample = s.id;
  S.text = s.text;
  S.date = s.written_at || "";
  resetResult();
  renderCheck();
}

function paintCounter() {
  const el = $("#counter");
  if (!el) return;
  const c = charCounter(textLength(S.text), MAX_TEXT_CHARS);
  el.textContent = c.text;
  el.className = `counter ${c.tone}`;
}

function renderCheck() {
  const v = $("#view-check");
  const samples = h(
    "div",
    { class: "samples", role: "group", "aria-label": "Sample posts" },
    S.samples.map((s) =>
      h(
        "button",
        { type: "button", "aria-pressed": String(S.sample === s.id), onclick: () => pickSample(s) },
        h("b", {}, s.label),
        h("span", { class: "muted" }, s.sub),
      ),
    ),
  );
  const txt = h("textarea", { id: "txt", rows: 4, "aria-describedby": "counter" });
  txt.value = S.text;
  txt.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      runCheck();
    }
  });
  txt.addEventListener("input", () => {
    S.text = txt.value;
    paintCounter();
    if (S.notice) {
      S.notice = null; // the hint was about the old text
      paintCheck();
    }
    const s = S.samples.find((x) => x.id === S.sample);
    if (!s || s.text !== S.text) {
      S.sample = null;
      samples.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false"));
    }
  });
  const guard = S.status?.demo_toggles
    ? h(
        "label",
        { class: "toggle" },
        h("input", { type: "checkbox", id: "tgGuard", checked: S.guardOn, onchange: (e) => (S.guardOn = e.target.checked) }),
        " Guard layer on ",
        h("span", { class: "muted" }, "(demo switch)"),
      )
    : null;
  const dt = h("input", { type: "date", id: "dt", class: "input", max: todayUTC() });
  dt.value = S.date;
  dt.addEventListener("change", () => (S.date = dt.value));
  v.replaceChildren(
    h(
      "div",
      { class: "check" },
      h(
        "div",
        { class: "main" },
        h(
          "div",
          { class: "card pad stack", style: "gap:12px" },
          h(
            "div",
            {},
            h("h1", { style: "font-size:24px" }, "Paste a post, an AI answer or an article"),
            h(
              "p",
              { class: "muted", style: "margin:4px 0 0" },
              "Receipts finds every number-based claim and checks it against CoinMarketCap data for the date it was written. Start with a sample:",
            ),
          ),
          samples,
          h("label", { for: "txt", class: "sr" }, "Text to check"),
          txt,
          h("div", { id: "counter", class: "counter" }),
          h(
            "div",
            { style: "display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center" },
            h(
              "label",
              { style: "display:flex;align-items:center;gap:8px;font-size:13px;color:var(--ink2)" },
              "Written on",
              dt,
              h("span", { class: "muted" }, "(empty = today)"),
            ),
            guard,
            h("button", { type: "button", class: "btn", id: "go", style: "margin-left:auto", title: "Ctrl/⌘ + Enter", onclick: runCheck }, "Check claims"),
          ),
          recaptcha ? recaptchaNote() : null,
        ),
        h("div", { id: "out" }),
      ),
      h(
        "aside",
        { class: "side" },
        h(
          "div",
          { class: "card pad" },
          h("h2", { style: "font-size:18px;margin-bottom:10px" }, "Run trace"),
          h("div", { class: "stages", id: "stages" }),
          h("p", { class: "muted trace-note" }, "Only step 2 uses an AI model. Every verdict is computed by plain code from CMC data."),
        ),
        h("div", { class: "card pad reply-side", id: "scoreCard" }),
      ),
    ),
  );
  paintCheck();
}

function paintStages() {
  const R = S.receipt;
  let stages = STAGES.map((s) => ({ ...s, state: "", note: "" }));
  if (R) stages = traceStages(R);
  else if (S.running) stages = runningStages(Date.now() - S.startedAt);
  $("#stages").replaceChildren(
    ...stages.map((s, i) =>
      h(
        "div",
        { class: `stage ${s.state}` },
        h("span", { class: "dot" }),
        h(
          "span",
          { class: "lbl" },
          `${i + 1}. ${s.label}`,
          s.note ? h("span", { class: "note muted" }, s.note) : null,
          // T3.15: step 4 links to this check's rows in the API log
          i === 3 && R && checkCallIds(R).length ? h("a", { class: "calls-link", href: `#api-log?check=${encodeURIComponent(R.id)}` }, "View calls →") : null,
        ),
        h("span", { class: "who" }, s.who),
      ),
    ),
  );
}

function banner(tone, ...children) {
  return h("div", { class: `banner ${tone}`, role: "status" }, h("span", {}, ...children));
}

function annotatedPost(R) {
  const marks = [
    ...R.guard.quarantined.map((q) => ({ text: q.text, kind: "inj" })),
    ...R.results.map((r, i) => ({ text: r.claim.span, kind: "claim", ref: i })),
  ];
  return segments(R.text, marks).map((seg) => {
    if (!seg.mark) return seg.text;
    if (seg.mark.kind === "inj") return h("mark", { class: "inj", title: "Quarantined by the guard layer" }, seg.text);
    const r = R.results[seg.mark.ref];
    return h(
      "mark",
      { class: `c ${VERDICTS[r.verdict].cls}${S.sel === seg.mark.ref ? " sel" : ""}` },
      h("button", { type: "button", "aria-label": `Show claim ${seg.mark.ref + 1}`, onclick: () => selectClaim(seg.mark.ref) }, seg.text),
    );
  });
}

function selectClaim(i) {
  S.sel = i;
  S.open.add(i);
  paintCheck();
  const el = document.getElementById(`claim-${i}`);
  if (el) {
    el.open = true;
    el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

function claimCard(r, i, R) {
  const typeLabel = TYPE_LABEL[r.claim.type] + (r.claim.subject ? ` · ${r.claim.subject}` : "");
  const day = r.claim.as_of || R.written_at;
  const calls = r.evidence.length
    ? h(
        "div",
        { class: "calls" },
        r.evidence.map((e) =>
          h(
            "div",
            { class: "call" },
            h("span", { class: "mono" }, `GET ${e.endpoint}`),
            " ",
            h("span", { class: "mono muted" }, JSON.stringify(e.params)),
            ` · ${e.served_from} · ${e.credits} credit(s) · ${e.fetched_at}`,
          ),
        ),
      )
    : h("span", { class: "muted", style: "font-size:13px" }, "No API call needed.");
  const details = h(
    "details",
    { class: `claim${S.sel === i ? " sel" : ""}`, id: `claim-${i}`, open: S.open.has(i) },
    h(
      "summary",
      {},
      pill(r.verdict),
      h("span", { class: "what" }, `“${r.claim.span}”`),
      h("span", { class: "chip" }, typeLabel),
      h(
        "span",
        { class: "cmp" },
        h("span", {}, "Claimed: ", h("b", { class: "mono" }, r.claimed_display)),
        h("span", {}, "CoinMarketCap: ", h("b", { class: "mono" }, r.actual_display)),
        h("span", {}, "Difference: ", h("b", { class: "mono" }, r.diff_display)),
        r.today_display ? h("span", {}, "Today: ", h("b", { class: "mono" }, r.today_display)) : null,
      ),
    ),
    h(
      "div",
      { class: "body" },
      h("p", { style: "margin:0;color:var(--ink2)" }, r.rule),
      h(
        "dl",
        { class: "kv" },
        h("dt", {}, "Claim date"),
        h("dd", {}, fmtDate(day)),
        h("dt", {}, "Extracted as"),
        h("dd", { class: "mono", style: "font-size:12px" }, JSON.stringify(r.claim)),
      ),
      calls,
    ),
  );
  details.addEventListener("toggle", () => {
    if (details.open) S.open.add(i);
    else S.open.delete(i);
    if (details.open && S.sel !== i) {
      S.sel = i;
      document.querySelectorAll("mark.c").forEach((m) => m.classList.toggle("sel", m.querySelector("button")?.getAttribute("aria-label") === `Show claim ${i + 1}`));
      document.querySelectorAll("details.claim").forEach((d) => d.classList.toggle("sel", d === details));
    }
  });
  return details;
}

function notes(R) {
  const out = dataNotices(R, R.plan).map((n) => banner(n.tone, n.text));
  out.push(...R.notes.map((n) => banner("blue", n)));
  const q = R.guard.quarantined;
  if (q.length) {
    out.push(
      banner(
        "",
        h("b", {}, `Guard layer: ${q.length} sentence${q.length === 1 ? "" : "s"} quarantined.`),
        ` It ${q[0].reasons.join(" and ")}. It was removed before the extractor model saw the text, and it can't change any verdict anyway, because verdicts are computed in code.`,
      ),
    );
  }
  if (R.withheld) out.push(banner("red", h("b", {}, "Result withheld. "), R.withheld_reason || ""));
  else if (!R.results.length) {
    out.push(banner("blue", "No checkable claims found. Try numbers like “BTC at $97K”, “ETH down 3% today”, “Fear & Greed at 40” or “Bitcoin dominance 58%”."));
  }
  return out;
}

function paintButton() {
  const secs = Math.floor((Date.now() - S.startedAt) / 1000);
  $("#go").disabled = S.running;
  $("#go").textContent = !S.running ? "Check claims" : secs >= 1 ? `Checking… ${secs} s` : "Checking…";
}

/** The parts that change every tick while a check runs. */
function paintProgress() {
  if (!$("#stages")) return;
  paintStages();
  paintButton();
}

function paintCheck() {
  if (!$("#stages")) return;
  paintStages();
  paintButton();
  paintCounter();
  const out = $("#out");
  const sc = $("#scoreCard");
  const R = S.receipt;
  if (S.error) {
    out.replaceChildren(banner("red", h("b", {}, "Couldn't check this text. "), S.error));
  } else if (S.notice) {
    out.replaceChildren(banner("blue", S.notice));
  } else if (!R) {
    out.replaceChildren(
      h("div", { class: "card empty" }, S.running ? "Checking against CoinMarketCap…" : "Pick a sample above and press ", S.running ? null : h("b", {}, "Check claims"), S.running ? null : ". Then click any highlighted claim."),
    );
  }
  const replyTitle = () => h("h2", { class: "card-title" }, "Reply you can post");
  sc.hidden = false;
  if (!R) {
    sc.replaceChildren(replyTitle(), h("p", { class: "muted", style: "margin:0;font-size:13px" }, "Appears after a check."));
    return;
  }
  // T3.12: the answer first. The scorecard heads the results; the reply sits in the sidebar on
  // wide screens and right under the scorecard on phones (CSS shows one of the two copies).
  const scored = R.results.length > 0 && !R.withheld;
  const sample = S.samples.find((s) => s.text === R.text);
  out.replaceChildren(
    h(
      "div",
      { class: "stack" },
      notes(R),
      scored ? summaryCard(R) : null,
      scored ? h("div", { class: "card pad stack reply-main", style: "gap:10px" }, replyTitle(), replyBlock(R)) : null,
      h(
        "div",
        { class: "card pad stack", style: "gap:10px" },
        h(
          "div",
          { class: "post" },
          h("div", { class: "meta" }, h("b", {}, sample ? sample.author : R.source && R.source !== "web" ? R.source : "Your text"), h("span", {}, `· written ${fmtDate(R.written_at)}`), h("span", {}, `· checked ${fmtTime(R.checked_at)}`)),
          annotatedPost(R),
        ),
        h("div", { style: "display:flex;flex-wrap:wrap;gap:6px;font-size:12px" }, VERDICT_ORDER.map(pill)),
      ),
      R.results.length ? h("div", { class: "claims" }, R.results.map((r, i) => claimCard(r, i, R))) : null,
    ),
  );
  if (scored) sc.replaceChildren(replyTitle(), replyBlock(R));
  else sc.hidden = true; // withheld or no claims: nothing to reply with
}

/** The scorecard at the top of the results: the headline and the five verdict tiles. */
function summaryCard(R) {
  return h(
    "div",
    { class: "card pad stack summary", style: "gap:12px" },
    h("div", {}, h("span", { class: "muted label" }, "Scorecard"), h("h2", { class: "headline" }, R.headline)),
    h(
      "div",
      { class: "score" },
      scoreTiles(R.summary).map((t) => h("div", { style: `background:var(--${t.color}-bg);color:var(--${t.color})` }, h("b", {}, t.count), h("span", {}, t.label))),
    ),
  );
}

/** The reply text and the copy / open buttons (rendered once per place it can appear). */
function replyBlock(R) {
  const origin = window.location.origin;
  const msg = h("span", { class: "muted", role: "status", style: "font-size:12px" });
  const copy = (text) => copyTo(text, msg);
  return h(
    "div",
    { class: "stack", style: "gap:8px" },
    h("pre", { class: "json reply" }, replyText(R, origin)),
    h(
      "div",
      { class: "actions" },
      h("button", { type: "button", class: "btn dark small", onclick: () => copy(replyText(R, origin)) }, "Copy reply"),
      h("button", { type: "button", class: "btn ghost small", onclick: () => copy(receiptMarkdown(R, origin)) }, "Copy full receipt"),
      h("a", { href: `/r/${encodeURIComponent(R.id)}`, target: "_blank", rel: "noopener" }, "Open receipt"),
      msg,
    ),
  );
}

// ------------------------------------------------------------------ router

const ROUTES = {
  check: renderCheck,
  rules: renderRules,
  connect: renderConnect,
  "api-log": renderLog,
};

function route() {
  const { route: r, check } = parseRoute(location.hash);
  for (const id of Object.keys(ROUTES)) $(`#view-${id}`).hidden = id !== r;
  document.querySelectorAll("nav.tabs a").forEach((a) => {
    if (a.dataset.route === r) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (r === "api-log") renderLog(check && { check, receipt: S.receipt?.id === check ? S.receipt : null });
  else ROUTES[r]();
}

async function start() {
  // the signed session cookie that lets this page call /api/check without an API key
  api("/api/session").catch(() => {});
  try {
    const status = await api("/api/status");
    S.status = status;
    $("#mockbar").hidden = !status.mock_mode;
    if (status.recaptcha_site_key) loadRecaptcha(status.recaptcha_site_key);
    const badge = statusBadge(status);
    const el = $("#statusBadge");
    el.textContent = badge.text;
    if (badge.warn) el.textContent += " · ⚠ plan limits hit";
    el.title = badge.warn ? `${el.textContent}\n${badge.warn}` : el.textContent; // full text when cut on a phone
  } catch {
    $("#statusBadge").textContent = "CMC status unavailable"; // the check still works without it
  }
  try {
    S.samples = await api("/api/samples");
  } catch {
    S.samples = [];
  }
  if (S.samples.length) {
    S.sample = S.samples[0].id;
    S.text = S.samples[0].text;
    S.date = S.samples[0].written_at || "";
  }
  refreshLogCount();
  window.addEventListener("hashchange", () => {
    route();
    window.scrollTo(0, 0);
  });
  route();
}

start();
