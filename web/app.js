// Receipts web UI: the prototype's "Check a post" view on the real API (SPEC §10, T3.1).
// Every string from the user or the API is set with textContent (h() never parses HTML).

import {
  VERDICTS,
  dataNotices,
  statusBadge,
  VERDICT_ORDER,
  TYPE_LABEL,
  fmtDate,
  fmtTime,
  receiptMarkdown,
  replyText,
  segments,
  traceStages,
} from "./lib.js";
import { $, api, copyTo, h, pill } from "./dom.js";
import { renderConnect, renderLog, renderRules } from "./views.js";

const S = { samples: [], sample: null, text: "", date: "", running: false, receipt: null, error: null, sel: null, status: null, guardOn: true };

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

async function runCheck() {
  if (S.running || !S.text.trim()) return;
  S.running = true;
  S.receipt = null;
  S.error = null;
  S.sel = null;
  paintCheck();
  const sample = S.samples.find((s) => s.id === S.sample && s.text === S.text);
  const payload = { text: S.text, source: sample ? sample.author : "web" };
  if (S.date) payload.written_at = S.date;
  if (!S.guardOn) payload.guard = false; // only offered when the server has DEMO_TOGGLES on
  try {
    try {
      S.receipt = await api("/api/check", await checkRequest(payload));
    } catch (err) {
      if (err.status !== 401) throw err;
      await api("/api/session"); // the UI session expired or the server restarted: renew once
      S.receipt = await api("/api/check", await checkRequest(payload)); // a new token: single-use
    }
  } catch (err) {
    S.error = err.message;
  } finally {
    S.running = false;
    paintCheck();
  }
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
  S.sample = s.id;
  S.text = s.text;
  S.date = s.written_at || "";
  S.receipt = null;
  S.error = null;
  renderCheck();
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
  const txt = h("textarea", { id: "txt", rows: 4, maxlength: 4000 });
  txt.value = S.text;
  txt.addEventListener("input", () => {
    S.text = txt.value;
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
  const dt = h("input", { type: "date", id: "dt", class: "input" });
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
            h("button", { type: "button", class: "btn", id: "go", style: "margin-left:auto", onclick: runCheck }, "Check claims"),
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
        h("div", { class: "card pad", id: "scoreCard" }),
      ),
    ),
  );
  paintCheck();
}

function paintStages() {
  const R = S.receipt;
  const names = ["Clean the input", "Extract claims", "Resolve coins & dates", "Fetch CMC data", "Compare with tolerances", "Verdicts + receipt"];
  const who = ["guard", "AI", "code", "CMC API", "code", "code"];
  const stages = R
    ? traceStages(R)
    : names.map((label, i) => ({ label, who: who[i], state: S.running ? "run" : "", note: "" }));
  $("#stages").replaceChildren(
    ...stages.map((s, i) =>
      h(
        "div",
        { class: `stage ${s.state}` },
        h("span", { class: "dot" }),
        `${i + 1}. ${s.label}`,
        s.note ? h("span", { class: "muted" }, `· ${s.note}`) : null,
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
    { class: `claim${S.sel === i ? " sel" : ""}`, id: `claim-${i}`, open: S.sel === i },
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

function paintCheck() {
  if (!$("#stages")) return;
  paintStages();
  $("#go").disabled = S.running;
  $("#go").textContent = S.running ? "Checking…" : "Check claims";
  const out = $("#out");
  const sc = $("#scoreCard");
  const R = S.receipt;
  if (S.error) {
    out.replaceChildren(banner("red", h("b", {}, "Couldn't check this text. "), S.error));
  } else if (!R) {
    out.replaceChildren(
      h("div", { class: "card empty" }, S.running ? "Checking against CoinMarketCap…" : "Pick a sample above and press ", S.running ? null : h("b", {}, "Check claims"), S.running ? null : ". Then click any highlighted claim."),
    );
  }
  if (!R) {
    sc.replaceChildren(h("h2", { style: "font-size:18px;margin-bottom:6px" }, "Scorecard"), h("p", { class: "muted", style: "margin:0;font-size:13px" }, "Appears after a check."));
    return;
  }
  const sample = S.samples.find((s) => s.text === R.text);
  out.replaceChildren(
    h(
      "div",
      { class: "stack" },
      notes(R),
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
  const origin = window.location.origin;
  const msg = h("span", { class: "muted", role: "status", style: "font-size:12px" });
  const copy = (text) => copyTo(text, msg);
  const colors = { correct: "ok", roughly_right: "close", outdated: "old", wrong: "bad", cant_check: "na" };
  sc.replaceChildren(
    h("h2", { style: "font-size:18px;margin-bottom:10px" }, "Scorecard"),
    R.withheld
      ? h("p", { style: "margin:0;color:var(--bad);font-weight:600" }, `Result withheld: ${R.withheld_reason || ""}`)
      : h(
          "div",
          {},
          h(
            "div",
            { class: "score" },
            VERDICT_ORDER.map((k) => h("div", { style: `background:var(--${colors[k]}-bg);color:var(--${colors[k]})` }, h("b", {}, R.summary[k]), h("span", {}, VERDICTS[k].label))),
          ),
          h("p", { style: "margin:12px 0 6px;font-weight:600" }, R.headline),
          R.results.length
            ? h(
                "div",
                { class: "stack", style: "gap:8px" },
                h("span", { class: "muted", style: "font-size:12px" }, "Reply you can post (copy):"),
                h("pre", { class: "json", style: "background:#F6F7F4;color:var(--ink);max-height:220px", id: "reply" }, replyText(R, origin)),
                h(
                  "div",
                  { class: "actions" },
                  h("button", { type: "button", class: "btn dark small", onclick: () => copy(replyText(R, origin)) }, "Copy reply"),
                  h("button", { type: "button", class: "btn ghost small", onclick: () => copy(receiptMarkdown(R, origin)) }, "Copy full receipt"),
                  h("a", { href: `/r/${encodeURIComponent(R.id)}`, target: "_blank", rel: "noopener" }, "Open receipt"),
                  msg,
                ),
              )
            : null,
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
  const r = location.hash.slice(1) in ROUTES ? location.hash.slice(1) : "check";
  for (const id of Object.keys(ROUTES)) $(`#view-${id}`).hidden = id !== r;
  document.querySelectorAll("nav.tabs a").forEach((a) => {
    if (a.dataset.route === r) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  ROUTES[r]();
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
    if (badge.warn) {
      el.title = badge.warn;
      el.textContent += " · ⚠ plan limits hit";
    }
  } catch {
    /* the check still works without the status line */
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
  window.addEventListener("hashchange", () => {
    route();
    window.scrollTo(0, 0);
  });
  route();
}

start();
