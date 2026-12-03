// The other tabs (T3.2): How claims are judged, API & MCP, API log. Wording from the prototype.
import { $, LOG_LIMIT, api, copyTo, h, pill, setLogCount } from "./dom.js";
import { TELEGRAM_BOT_URL, VERDICT_ORDER, cachedCallIds, checkCallIds } from "./lib.js";

const VERDICT_TEXT = {
  correct: "Within the tight tolerance for its type at the claim's date.",
  roughly_right: "Within the loose tolerance: rounding or approximate wording (\"about\", \"nearly\").",
  outdated: "Correct on the date it was written, but today's value differs beyond tolerance. Matters for old posts that get re-shared.",
  wrong: "Outside tolerance, or the wrong direction (said up, was down).",
  cant_check: "A forecast or opinion, an unknown coin, or data the key's plan can't reach. Never guessed.",
};

const STEPS = [
  ["code", "1 · Clean the input", "The guard quarantines sentences that try to instruct the AI"],
  ["ai", "2 · Extract claims (AI)", "LLM returns strict JSON: type, coin, value, time window. Nothing else."],
  ["code", "3 · Resolve", "symbol → CMC id, “this week” → 7d, post date → the date to check"],
  ["code", "4 · Fetch CMC data", "latest or historical, cached, every call logged"],
  ["code", "5 · Compare", "fixed tolerances per claim type"],
  ["code", "6 · Verdict + receipt", "a reply you can post, plus the full receipt"],
];

const title = (text, intro) =>
  h("div", {}, h("h1", { style: "font-size:28px" }, text), intro ? h("p", { class: "muted", style: "margin:4px 0 0;max-width:860px" }, ...intro) : null);

function errorCard(err) {
  return h("div", { class: "banner red", role: "status" }, h("span", {}, `Couldn't load this page: ${err.message}`));
}

// ------------------------------------------------------------------ How claims are judged

export async function renderRules() {
  const v = $("#view-rules");
  const flow = h(
    "div",
    { class: "flow" },
    STEPS.flatMap(([kind, name, text], i) => [
      h("div", { class: `box ${kind}` }, h("b", {}, name), h("span", { class: "muted", style: "font-size:13px" }, text)),
      i < STEPS.length - 1 ? h("span", { class: "arrow", "aria-hidden": "true" }, "→") : null,
    ]),
  );
  const table = h("div", { class: "card pad" }, h("h2", { style: "font-size:18px;margin-bottom:8px" }, "Claim types, data and tolerances"), h("div", { class: "empty" }, "Loading…"));
  v.replaceChildren(
    h(
      "div",
      { class: "stack" },
      title("How claims are judged", [
        "An AI model only ",
        h("b", {}, "finds"),
        " the claims and turns them into structured data. Whether a claim is true is decided by code, from CoinMarketCap data, for the date the text was written. So the model can't make up a verdict, and a post can't talk its way into one.",
      ]),
      h(
        "div",
        { class: "card pad stack" },
        h("h2", { style: "font-size:18px" }, "The pipeline"),
        flow,
        h("p", { class: "muted", style: "margin:0;font-size:12px" }, "Solid border = plain code. Dashed border = AI model. Consistency check: if the text has numbers but the extractor returns no claims, the result is withheld."),
      ),
      h(
        "div",
        { class: "card pad" },
        h("h2", { style: "font-size:18px;margin-bottom:8px" }, "Verdicts"),
        h("div", { class: "scroll" }, h("table", {}, h("tbody", {}, VERDICT_ORDER.map((k) => h("tr", {}, h("td", {}, pill(k)), h("td", {}, VERDICT_TEXT[k])))))),
      ),
      table,
    ),
  );
  try {
    const rows = await api("/api/rules");
    table.replaceChildren(
      h("h2", { style: "font-size:18px;margin-bottom:8px" }, "Claim types, data and tolerances"),
      h(
        "div",
        { class: "scroll" },
        h(
          "table",
          {},
          h("thead", {}, h("tr", {}, ["Claim type", "Example", "CMC endpoint", "Correct", "Roughly right"].map((t) => h("th", {}, t)))),
          h(
            "tbody",
            {},
            rows.map((r) =>
              h(
                "tr",
                {},
                h("td", {}, r.label),
                h("td", {}, r.example),
                h("td", { class: "mono", style: "font-size:12px" }, r.endpoint),
                r.checked ? h("td", {}, r.correct) : h("td", { colspan: 2 }, r.rule),
                r.checked ? h("td", {}, r.roughly_right) : null,
              ),
            ),
          ),
        ),
      ),
      h("p", { class: "muted", style: "margin:10px 0 0;font-size:12px" }, "These bands come from the live settings (the same table the checkers use), and every receipt repeats the rule it was judged by. Band edges count as inside."),
    );
  } catch (err) {
    table.replaceChildren(errorCard(err));
  }
}

// ------------------------------------------------------------------ API & MCP

export function snippets(origin) {
  return {
    rest: `# RECEIPTS_KEY: an API key from the maintainer (this page itself needs none)
curl -s ${origin}/api/check -H "Authorization: Bearer $RECEIPTS_KEY" \\
  -H 'content-type: application/json' -d '{
  "text": "BTC is ripping! Up 15% this week and sitting at $97K.",
  "written_at": "2026-11-22",
  "source": "x.com/moonmaxi_/status/123"
}'

200 OK  (abridged)
{
  "id": "r_7Kq2mXa1",
  "headline": "Mixed: 1 of 2 check out, 1 wrong.",
  "summary": {"correct": 1, "roughly_right": 0, "outdated": 0, "wrong": 1, "cant_check": 0},
  "results": [
    {"claim": {"span": "Up 15% this week", "type": "change", "subject": "BTC", "value": "15", "window": "7d"},
     "verdict": "wrong", "claimed_display": "+15.00% (7d)", "actual_display": "+3.40% (7d)",
     "diff_display": "+11.60 pts", "rule": "% change within ±1 points is correct, …",
     "evidence": [{"endpoint": "/v3/cryptocurrency/quotes/latest", "served_from": "live", "credits": 1}]}
  ]
}
Full receipt: ${origin}/r/<id>`,
    mcp: `# librechat.yaml: give any agent a fact-check tool
mcpServers:
  receipts:
    type: streamable-http
    url: "${origin}/mcp"
    headers:
      Authorization: "Bearer \${RECEIPTS_KEY}"   # an API key from the maintainer

# Tool: check_claims(text: string, written_at?: date) -> receipt
# Use it to check an agent's own draft before it answers,
# or to check what CMC AI or another chatbot told you.`,
    claude: `// Claude Desktop / Claude Code (stdio, from a clone of the repo)
{
  "mcpServers": {
    "receipts": {
      "command": "uv",
      "args": ["--directory", "/path/to/receipts", "run", "receipts-mcp"]
    }
  }
}
// Keys stay in that folder's .env, never in this file.`,
  };
}

/** T3.16: how to use the Telegram bot, with a link that opens it. */
function telegramCard() {
  const name = TELEGRAM_BOT_URL.slice(TELEGRAM_BOT_URL.lastIndexOf("/") + 1);
  return h(
    "div",
    { class: "card pad stack", style: "gap:8px" },
    h(
      "div",
      { style: "display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap" },
      h("h2", { style: "font-size:16px" }, "Telegram bot"),
      h(
        "a",
        { class: "btn small", href: TELEGRAM_BOT_URL, target: "_blank", rel: "noopener noreferrer",
          style: "display:inline-flex;align-items:center;text-decoration:none" },
        `Open @${name}`,
      ),
    ),
    h(
      "ol",
      { style: "margin:0;padding-left:20px" },
      h("li", {}, "Open the bot and press Start (no account or key needed)."),
      h("li", {}, "Forward it any post, or paste the text. A forwarded message is checked for the date it was first posted."),
      h("li", {}, ["In groups, send ", h("span", { class: "mono" }, "/check <text>"), ", or reply ", h("span", { class: "mono" }, "/check"), " to a message."]),
    ),
    h("p", { class: "muted", style: "margin:0;font-size:13px" }, "Each claim gets a verdict and a link to the full receipt."),
  );
}

export function renderConnect() {
  const snip = snippets(window.location.origin);
  const msg = h("span", { class: "muted", role: "status", style: "font-size:12px" });
  const block = (key, label) =>
    h(
      "div",
      { class: "card pad stack", style: "gap:8px" },
      h(
        "div",
        { style: "display:flex;justify-content:space-between;align-items:center;gap:8px" },
        h("h2", { style: "font-size:16px" }, label),
        h("button", { type: "button", class: "btn ghost small", onclick: () => copyTo(snip[key], msg) }, "Copy"),
      ),
      h("pre", { class: "json" }, snip[key]),
    );
  $("#view-connect").replaceChildren(
    h(
      "div",
      { class: "stack" },
      title("API & MCP", [
        "The same checker is available four ways: this web page, the Telegram bot, a REST endpoint, and an MCP tool, ",
        h("span", { class: "mono" }, "check_claims"),
        ". With the MCP tool, any AI agent can check its own draft, or another chatbot's answer, before you act on it. That complements CoinMarketCap's own MCP server and CMC AI instead of copying them.",
      ]),
      telegramCard(),
      block("rest", "REST API"),
      block("mcp", "MCP tool for agents (LibreChat)"),
      block("claude", "Claude Desktop / Claude Code"),
      msg,
    ),
  );
}

// ------------------------------------------------------------------ API log

/**
 * The API log tab. `filter` = {check, receipt?} shows only the calls behind one check's numbers
 * (T3.15, the run trace's "View calls" link); the receipt is fetched when the page doesn't have it.
 */
export async function renderLog(filter = null) {
  const v = $("#view-api-log");
  v.replaceChildren(title("API log"), h("div", { class: "card empty" }, "Loading…"));
  let rows;
  let cached = 0; // filtered view: calls this check got from the cache (their rows are the original fetch)
  try {
    if (filter) {
      const receipt = filter.receipt || (await api(`/api/receipts/${encodeURIComponent(filter.check)}`));
      const ids = checkCallIds(receipt);
      cached = cachedCallIds(receipt).length;
      rows = ids.length ? await api(`/api/log?ids=${ids.join(",")}`) : [];
    } else {
      rows = await api(`/api/log?limit=${LOG_LIMIT}`);
      setLogCount(rows.length);
    }
  } catch (err) {
    v.replaceChildren(title("API log"), errorCard(err));
    return;
  }
  const used = [...new Set(rows.map((r) => r.endpoint))];
  const credits = rows.reduce((n, r) => n + r.credits, 0);
  const errors = rows.filter((r) => r.http_status == null || r.http_status >= 400).length;
  const msg = h("span", { class: "muted", role: "status", style: "font-size:12px" });
  const list = `CMC API endpoints used:\n${used.map((u) => `- GET ${u}`).join("\n")}`;
  v.replaceChildren(
    h(
      "div",
      { class: "stack" },
      h(
        "div",
        { style: "display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:flex-end" },
        title(
          "API log",
          filter
            ? ["The CoinMarketCap requests behind the numbers in check ", h("span", { class: "mono" }, filter.check), ", newest first, with the key stripped. A call that backs several claims is listed once.", cached ? ` ${cached} of them came from the cache for this check and cost it nothing; their rows show the original request, with its time and credits.` : null]
            : ["The latest CoinMarketCap requests made by this server, newest first, with the key stripped. Repeat requests are served from cache and cost nothing."],
        ),
        h(
          "div",
          { class: "actions" },
          msg,
          filter ? h("a", { href: `/r/${encodeURIComponent(filter.check)}`, target: "_blank", rel: "noopener" }, "Open receipt") : null,
          filter ? h("a", { class: "btn ghost small", href: "#api-log" }, "Show all calls") : null,
          h("button", { type: "button", class: "btn ghost small", onclick: () => copyTo(list, msg) }, "Copy endpoints used"),
        ),
      ),
      h(
        "div",
        { style: "display:flex;flex-wrap:wrap;gap:8px" },
        h("span", { class: "chip" }, `${rows.length} calls`),
        h("span", { class: "chip" }, `${credits} credits`),
        h("span", { class: "chip" }, `${errors} errors`),
        h("span", { class: "chip" }, `${used.length} endpoints`),
      ),
      h(
        "div",
        { class: "card scroll" },
        rows.length
          ? h(
              "table",
              {},
              h("thead", {}, h("tr", {}, ["Time (UTC)", "Endpoint", "Params", "Status", "Served from", "Credits", "ms"].map((t, i) => h("th", { class: i >= 5 ? "r" : null }, t)))),
              h(
                "tbody",
                {},
                rows.map((r) =>
                  h(
                    "tr",
                    {},
                    h("td", { class: "mono", style: "font-size:12px;white-space:nowrap" }, `${r.ts.slice(0, 10)} ${r.ts.slice(11, 19)}`),
                    h("td", { class: "mono", style: "font-size:12px" }, r.endpoint),
                    h("td", { class: "mono", style: "font-size:12px" }, JSON.stringify(r.params)),
                    h("td", {}, h("span", { class: `status ${r.http_status != null && r.http_status < 400 ? "ok" : "err"}` }, r.http_status ?? "—", r.error_code && r.error_code !== "0" ? ` (${r.error_code})` : "")),
                    h("td", {}, r.served_from),
                    h("td", { class: "r mono" }, r.credits),
                    h("td", { class: "r mono" }, r.duration_ms ?? "—"),
                  ),
                ),
              ),
            )
          : h("div", { class: "empty" }, filter ? "This check made no CoinMarketCap calls." : "No calls yet. Check a post first."),
      ),
    ),
  );
}
