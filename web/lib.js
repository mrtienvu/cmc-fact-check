// Pure helpers for the web UI (no DOM): verdict labels, highlight segments, reply text and the
// Markdown receipt. Tested with `node --test tests/web/` (no dependencies).

// API verdict -> prototype class, icon and label (wording kept from the prototype).
export const VERDICTS = {
  correct: { cls: "true", icon: "✓", label: "Correct", reply: "✅" },
  roughly_right: { cls: "close", icon: "≈", label: "Roughly right", reply: "≈" },
  outdated: { cls: "outdated", icon: "⏱", label: "True then, outdated now", reply: "⏱" },
  wrong: { cls: "false", icon: "✕", label: "Wrong", reply: "❌" },
  cant_check: { cls: "na", icon: "?", label: "Can't check", reply: "❓" },
};
// Must match receipts.check.pipeline.GUARD_OFF_NOTE (a pytest checks this).
export const GUARD_OFF_NOTE = "Demo: the guard layer was switched off for this check.";

// The public Telegram bot (also hard-coded in index.html; a pytest ties the two).
export const TELEGRAM_BOT_URL = "https://t.me/FactorChecker_bot";

export const VERDICT_ORDER = ["correct", "roughly_right", "outdated", "wrong", "cant_check"];

// Verdict -> the colour tokens in styles.css (--ok / --ok-bg, …).
const SCORE_COLOR = { correct: "ok", roughly_right: "close", outdated: "old", wrong: "bad", cant_check: "na" };

/** The scorecard's five tiles, in verdict order (T3.12). */
export function scoreTiles(summary) {
  return VERDICT_ORDER.map((verdict) => ({
    verdict,
    count: summary[verdict] ?? 0,
    label: VERDICTS[verdict].label,
    color: SCORE_COLOR[verdict],
  }));
}

// Must match Settings.max_text_chars' default (a pytest checks this; the server enforces it).
export const MAX_TEXT_CHARS = 4000;
// A check that takes longer than this is aborted in the browser (T3.11).
export const CHECK_TIMEOUT_MS = 60000;

/** Characters as the server counts them (Python len(): code points, not UTF-16 units). */
export function textLength(text) {
  return [...text].length;
}

const num = (n) => n.toLocaleString("en-US");

/** The counter under the text box: tone "" | "warn" (≥ 90 %) | "over" (refused). */
export function charCounter(n, max) {
  const text = `${num(n)} / ${num(max)}`;
  if (n > max) return { text: `${text} · ${num(n - max)} too many: shorten the text to check it`, tone: "over" };
  return { text, tone: n >= max * 0.9 ? "warn" : "" };
}

/** Today's date in UTC as YYYY-MM-DD (the server judges dates in UTC). */
export function todayUTC(now = new Date()) {
  return now.toISOString().slice(0, 10);
}

/** The API log tab's count chip ("" hides it; a full page shows "200+"). */
export function logCountLabel(n, limit) {
  if (!n) return "";
  return n >= limit ? `${n}+` : String(n);
}

export const TYPE_LABEL = {
  price: "Price",
  change: "% change",
  mcap: "Market cap",
  total_mcap: "Total market cap",
  btc_dominance: "BTC dominance",
  fear_greed: "Fear & Greed",
  rank: "Rank",
  ath: "All-time high",
  altseason: "Altcoin Season",
  rwa_avg_price: "Tokenized price",
  rwa_premium: "Issuer premium",
  forecast: "Forecast",
  other: "Other claim",
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-22" -> "22 Nov 2026" (UTC calendar date, like formatting.format_date). */
export function fmtDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** "2026-11-25T09:30:00+00:00" -> "09:30 UTC". */
export function fmtTime(iso) {
  return `${iso.slice(11, 16)} UTC`;
}

/**
 * Split `text` into plain and marked pieces for the highlighted post.
 * marks: [{text, kind, ref}] (kind "claim" | "inj"); the first unused occurrence of each text
 * is marked, overlapping marks are skipped. Returns [{text, mark?: {kind, ref}}] covering text.
 */
export function segments(text, marks) {
  const taken = [];
  for (const m of marks) {
    if (!m.text) continue;
    let from = 0;
    let start = text.indexOf(m.text, from);
    while (start !== -1 && taken.some((t) => start < t.end && start + m.text.length > t.start)) {
      from = start + 1;
      start = text.indexOf(m.text, from);
    }
    if (start === -1) continue;
    taken.push({ start, end: start + m.text.length, kind: m.kind, ref: m.ref });
  }
  taken.sort((a, b) => a.start - b.start);
  const out = [];
  let pos = 0;
  for (const t of taken) {
    if (t.start > pos) out.push({ text: text.slice(pos, t.start) });
    out.push({ text: text.slice(t.start, t.end), mark: { kind: t.kind, ref: t.ref } });
    pos = t.end;
  }
  if (pos < text.length) out.push({ text: text.slice(pos) });
  return out;
}

/** The first sentence of a rule, for the short reply. */
function firstSentence(rule) {
  const i = rule.indexOf(". ");
  return i === -1 ? rule.replace(/\.$/, "") : rule.slice(0, i);
}

/** The prototype's "Reply you can post" text, with the real receipt link. */
export function replyText(receipt, origin) {
  const lines = receipt.results.map((r) => {
    const v = VERDICTS[r.verdict];
    const what = r.verdict === "cant_check" ? firstSentence(r.rule) : `CMC says ${r.actual_display}`;
    return `${v.reply} "${r.claim.span}": ${what}`;
  });
  const head =
    `🧾 Checked against CoinMarketCap data (${fmtDate(receipt.written_at)} post, checked ` +
    `${fmtDate(receipt.checked_at.slice(0, 10))} ${fmtTime(receipt.checked_at)}):`;
  return [head, ...lines, `Full receipt: ${origin}/r/${receipt.id}`].join("\n");
}

/** The full receipt as Markdown (prototype's receiptMd, from the real receipt). */
export function receiptMarkdown(receipt, origin) {
  const cell = (s) => String(s).replace(/\|/g, "\\|").replace(/\n/g, " ");
  const rows = receipt.results.map(
    (r) =>
      `| ${cell(r.claim.span)} | ${TYPE_LABEL[r.claim.type]} | ${cell(r.claimed_display)} | ` +
      `${cell(r.actual_display)} | ${cell(r.diff_display)} | ${VERDICTS[r.verdict].label} |`,
  );
  const calls = new Map();
  for (const r of receipt.results) {
    for (const e of r.evidence) calls.set(`${e.endpoint} ${JSON.stringify(e.params)}`, e);
  }
  const callLines = [...calls.values()].map(
    (e) => `- GET ${e.endpoint} ${JSON.stringify(e.params)} · ${e.served_from} · ${e.credits} credit(s)`,
  );
  return [
    "# Receipt",
    "",
    `${receipt.headline}`,
    "",
    `Written ${receipt.written_at}. Checked ${receipt.checked_at} (plan: ${receipt.plan}). ` +
      `${origin}/r/${receipt.id}`,
    "",
    ...receipt.text.split("\n").map((l) => `> ${l}`),
    "",
    "| Claim | Type | Claimed | CoinMarketCap | Diff | Verdict |",
    "|---|---|---|---|---|---|",
    ...rows,
    "",
    "API calls:",
    ...(callLines.length ? callLines : ["- none"]),
    "",
  ].join("\n");
}

export const STAGES = [
  { label: "Clean the input", who: "guard" },
  { label: "Extract claims", who: "AI" },
  { label: "Resolve coins & dates", who: "code" },
  { label: "Fetch CMC data", who: "CMC API" },
  { label: "Compare with tolerances", who: "code" },
  { label: "Verdicts + receipt", who: "code" },
];
// When each stage starts while a check runs (ms). The API answers in one call, so this is a
// guide: the AI step takes most of the time, and the trace holds at "Fetch CMC data" until the
// receipt arrives; it never shows compare or verdicts as done before that.
const STAGE_STARTS = [0, 300, 8000, 8500];

/** The trace while a check is running, `ms` after it started. */
export function runningStages(ms) {
  let current = 0;
  STAGE_STARTS.forEach((start, i) => {
    if (ms >= start) current = i;
  });
  return STAGES.map((s, i) => ({
    ...s,
    state: i < current ? "done" : i === current ? "run" : "",
    note: i === current && ms >= 1000 ? `${Math.floor(ms / 1000)} s` : "",
  }));
}

/** The six run-trace stages, filled in from the receipt (the API answers in one call). */
/** The receipt's evidence, one entry per CMC call (a call that backs several claims counts once). */
function uniqueCalls(receipt) {
  const byId = new Map();
  const out = [];
  for (const e of receipt.results.flatMap((r) => r.evidence)) {
    if (!e.call_id) out.push(e); // 0 = not logged (no database): can't tell repeats apart
    else if (!byId.has(e.call_id)) {
      byId.set(e.call_id, out.length);
      out.push(e);
    } else if (out[byId.get(e.call_id)].served_from === "cache") out[byId.get(e.call_id)] = e; // the fetch, with its credits, wins over a cache hit
  }
  return out;
}

/** Call ids this check only got from the cache: their api_log rows are an earlier request. */
export function cachedCallIds(receipt) {
  return uniqueCalls(receipt)
    .filter((e) => e.call_id && e.served_from === "cache")
    .map((e) => e.call_id);
}

/** The api_log ids behind a receipt's numbers, unique, in evidence order (T3.15). */
export function checkCallIds(receipt) {
  return uniqueCalls(receipt).map((e) => e.call_id).filter(Boolean);
}

export const ROUTE_NAMES = ["check", "rules", "connect", "api-log"];

/** "#api-log?check=r_x" → {route: "api-log", check: "r_x"}; unknown views → the check view. */
export function parseRoute(hash) {
  const [name, query = ""] = hash.replace(/^#/, "").split("?", 2);
  const route = ROUTE_NAMES.includes(name) ? name : "check";
  const check = route === "api-log" ? new URLSearchParams(query).get("check") || null : null;
  return { route, check };
}

export function traceStages(receipt) {
  const calls = uniqueCalls(receipt);
  const credits = calls.reduce((n, e) => n + e.credits, 0);
  const q = receipt.guard.quarantined.length;
  const ex = receipt.extraction;
  const n = receipt.results.length;
  const guardOff = (receipt.notes || []).includes(GUARD_OFF_NOTE);
  const coins = new Set(receipt.results.map((r) => r.claim.subject).filter(Boolean)).size;
  const compared = receipt.results.filter((r) => r.verdict !== "cant_check").length;
  const day = fmtDate(receipt.written_at);
  const resolved = coins ? `${coins} coin${coins === 1 ? "" : "s"} · ${day}` : day;
  return [
    {
      label: "Clean the input",
      who: "guard",
      state: guardOff ? "fail" : "done",
      note: guardOff ? "off (demo)" : q ? `${q} quarantined` : "clean",
    },
    {
      label: "Extract claims",
      who: ex.extractor === "llm" ? "AI" : "rules",
      state: receipt.withheld ? "fail" : "done",
      note: receipt.withheld ? "withheld" : `${n} claim${n === 1 ? "" : "s"}`,
    },
    { label: "Resolve coins & dates", who: "code", state: "done", note: receipt.withheld ? "" : resolved },
    {
      label: "Fetch CMC data",
      who: "CMC API",
      state: "done",
      note: `${calls.length} call${calls.length === 1 ? "" : "s"}, ${credits} credit${credits === 1 ? "" : "s"}`,
    },
    { label: "Compare with tolerances", who: "code", state: "done", note: receipt.withheld ? "" : `${compared} compared` },
    { label: "Verdicts + receipt", who: "code", state: "done", note: receipt.id },
  ];
}

/**
 * Banners about where the data came from (T3.3): snapshot fallbacks, plan limits, rate limits,
 * CMC outages. Returns [{tone, text}] ("" orange, "blue", "red"), most serious first.
 */
export function dataNotices(receipt, plan) {
  const reasons = receipt.results.map((r) => r.reason);
  const count = (reason) => reasons.filter((r) => r === reason).length;
  const claims = (n) => `${n} claim${n === 1 ? "" : "s"}`;
  const out = [];
  if (count("cmc_unavailable")) {
    out.push({ tone: "red", text: `CoinMarketCap didn't respond for ${claims(count("cmc_unavailable"))}; they show “Can't check”. Try again later.` });
  }
  if (count("rate_limited")) {
    out.push({ tone: "", text: `CoinMarketCap's rate limit was reached for ${claims(count("rate_limited"))}; they show “Can't check”. Try again in a minute.` });
  }
  if (count("plan")) {
    out.push({ tone: "", text: `${claims(count("plan"))} need CoinMarketCap data that the current API plan (${plan}) doesn't include, and no saved snapshot covers that date. They show “Can't check” instead of a guess.` });
  }
  const snap = receipt.results.filter((r) => r.evidence.some((e) => e.served_from === "snapshot")).length;
  if (snap) {
    out.push({ tone: "blue", text: `${claims(snap)} used Receipts' own saved CoinMarketCap snapshots, because CoinMarketCap's live data wasn't available for that date (plan limit, rate limit or outage). The receipt shows when each snapshot was taken.` });
  }
  return out;
}

/** The header badge text from /api/status. */
export function statusBadge(status) {
  const plan = status.plan ? status.plan[0].toUpperCase() + status.plan.slice(1) : "?";
  const parts = [`CMC plan: ${plan}`];
  if (status.mock_mode) parts.push("demo data");
  const cov = status.snapshot_coverage || {};
  if (cov.from && cov.to) parts.push(`snapshots ${fmtDate(cov.from.slice(0, 10))} – ${fmtDate(cov.to.slice(0, 10))}`);
  return { text: parts.join(" · "), warn: status.last_plan_error ? `Last plan error: ${status.last_plan_error}` : null };
}
