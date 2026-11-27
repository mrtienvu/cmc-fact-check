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
export const VERDICT_ORDER = ["correct", "roughly_right", "outdated", "wrong", "cant_check"];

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

/** The six run-trace stages, filled in from the receipt (the API answers in one call). */
export function traceStages(receipt) {
  const calls = receipt.results.flatMap((r) => r.evidence);
  const credits = calls.reduce((n, e) => n + e.credits, 0);
  const q = receipt.guard.quarantined.length;
  const ex = receipt.extraction;
  const n = receipt.results.length;
  return [
    { label: "Clean the input", who: "guard", state: "done", note: q ? `${q} quarantined` : "clean" },
    {
      label: "Extract claims",
      who: ex.extractor === "llm" ? "AI" : "rules",
      state: receipt.withheld ? "fail" : "done",
      note: receipt.withheld ? "withheld" : `${n} claim${n === 1 ? "" : "s"}`,
    },
    { label: "Resolve coins & dates", who: "code", state: "done", note: "" },
    {
      label: "Fetch CMC data",
      who: "CMC API",
      state: "done",
      note: `${calls.length} call${calls.length === 1 ? "" : "s"}, ${credits} credit${credits === 1 ? "" : "s"}`,
    },
    { label: "Compare with tolerances", who: "code", state: "done", note: "" },
    { label: "Verdicts + receipt", who: "code", state: "done", note: "" },
  ];
}
