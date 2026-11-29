"""The public receipt page `/r/{id}` (SPEC §8): plain server-rendered HTML, no scripts.

Every string that came from the user, the extractor or CMC goes through `html.escape`
(CLAUDE.md §4.10), and the response carries a CSP that forbids scripts. Wording and colours
follow the prototype (`docs/prototype/index.html`).
"""

from __future__ import annotations

import json
from datetime import datetime
from html import escape

from receipts.formatting import format_date, format_datetime
from receipts.models import CheckResult, Evidence, Receipt

# No scripts; the self-hosted fonts and the favicon (T3.10) come from this origin only.
CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
    "base-uri 'none'"
)
ICON = '<link rel="icon" href="/favicon.svg" type="image/svg+xml">'
_LATIN = (
    "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,"
    "U+2000-206F,U+2074,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
)
# The same @font-face rules as web/styles.css (files in web/fonts/, OFL).
FONT_FACES = "".join(
    f"@font-face{{font-family:'{family}';font-style:normal;font-display:swap;"
    f"font-weight:{weight};src:url('/fonts/{file}') format('woff2');unicode-range:{_LATIN}}}"
    for family, file, weight in (
        ("Inter", "inter.woff2", "100 900"),
        ("Space Grotesk", "space-grotesk.woff2", "300 700"),
        ("JetBrains Mono", "jetbrains-mono.woff2", "100 800"),
    )
)
VERDICT_LABEL = {
    "correct": ("ok", "✓", "Correct"),
    "roughly_right": ("close", "≈", "Roughly right"),
    "outdated": ("old", "⏱", "True then, outdated now"),
    "wrong": ("bad", "✕", "Wrong"),
    "cant_check": ("na", "?", "Can't check"),
}
TYPE_LABEL = {
    "price": "Price",
    "change": "% change",
    "mcap": "Market cap",
    "total_mcap": "Total market cap",
    "btc_dominance": "BTC dominance",
    "fear_greed": "Fear & Greed",
    "rank": "Rank",
    "ath": "All-time high",
    "altseason": "Altcoin Season",
    "rwa_avg_price": "Tokenized price",
    "rwa_premium": "Issuer premium",
    "forecast": "Forecast",
    "other": "Other claim",
}
STYLE = (
    FONT_FACES
    + """
:root{--bg:#F3F4F1;--card:#fff;--line:#E1E3DE;--ink:#15171A;--ink2:#3A3F46;--muted:#5A616B;
--accent:#0F6B5C;--ok:#166534;--ok-bg:#DCF3E3;--close:#1E4E8C;--close-bg:#E2ECF9;--old:#8A4B08;
--old-bg:#FDF0D9;--bad:#991B1B;--bad-bg:#FDE4E4;--na:#4B5563;--na-bg:#ECEEF1;
--mono:'JetBrains Mono',ui-monospace,monospace}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/22px Inter,system-ui,sans-serif}main{max-width:820px;margin:0 auto;padding:24px 16px 64px}
h1{font-family:'Space Grotesk',Inter,sans-serif;font-size:22px;line-height:30px;margin:0 0 6px}
.muted{color:var(--muted)}.mono{font-family:var(--mono)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;
padding:16px 18px;margin:14px 0}
blockquote{margin:0;white-space:pre-wrap;color:var(--ink2)}
.v{display:inline-flex;gap:6px;align-items:center;padding:2px 10px;
border-radius:999px;font-weight:600;font-size:13px}
.v.ok{color:var(--ok);background:var(--ok-bg)}.v.close{color:var(--close);background:var(--close-bg)}
.v.old{color:var(--old);background:var(--old-bg)}.v.bad{color:var(--bad);background:var(--bad-bg)}
.v.na{color:var(--na);background:var(--na-bg)}
.chip{padding:2px 9px;border-radius:999px;background:#ECEEEA;font-size:12px}
details{border-top:1px solid var(--line);padding:12px 0}details:first-of-type{border-top:0}
summary{cursor:pointer;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center}
.cmp{display:flex;flex-wrap:wrap;gap:4px 16px;width:100%;font-size:13px;color:var(--ink2)}
.call{font-size:12px;overflow-wrap:anywhere;margin:6px 0 0}ul{margin:6px 0 0;padding-left:20px}
.score{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:12px 0 4px}
.tile{border-radius:10px;padding:8px 6px;text-align:center;display:flex;flex-direction:column}
.tile b{font-family:'Space Grotesk',Inter,sans-serif;font-size:22px;line-height:26px}
.tile span{font-size:11px;line-height:15px}
.tile.ok{color:var(--ok);background:var(--ok-bg)}.tile.close{color:var(--close);background:var(--close-bg)}
.tile.old{color:var(--old);background:var(--old-bg)}.tile.bad{color:var(--bad);background:var(--bad-bg)}
.tile.na{color:var(--na);background:var(--na-bg)}
@media (max-width:520px){.score{grid-template-columns:repeat(3,minmax(0,1fr))}}
"""
)
# The link preview image for X, Telegram, Slack… (web/og.png, 1200x630).
OG_IMAGE = "/og.png"
SHARE_WORD = {
    "correct": "correct",
    "roughly_right": "roughly right",
    "outdated": "outdated",
    "wrong": "wrong",
    "cant_check": "can't check",
}


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _call(ev: Evidence) -> str:
    params = json.dumps(ev.params, ensure_ascii=False, sort_keys=True)
    return (
        f'<p class="call"><span class="mono">GET {_e(ev.endpoint)}</span> '
        f'<span class="mono muted">{_e(params)}</span> · {_e(ev.served_from)} · '
        f"{ev.credits} credit(s) · {_e(ev.fetched_at)}</p>"
    )


def _result(r: CheckResult) -> str:
    cls, icon, label = VERDICT_LABEL[r.verdict]
    subject = f" · {_e(r.claim.subject)}" if r.claim.subject else ""
    today = (
        f"<span>Today: <b class='mono'>{_e(r.today_display)}</b></span>" if r.today_display else ""
    )
    calls = (
        "".join(_call(ev) for ev in r.evidence) or '<p class="call muted">No API call needed.</p>'
    )
    return (
        f'<details><summary><span class="v {cls}"><span aria-hidden="true">{icon}</span>'
        f"{_e(label)}</span><span>“{_e(r.claim.span)}”</span>"
        f'<span class="chip">{_e(TYPE_LABEL[r.claim.type])}{subject}</span>'
        f'<span class="cmp"><span>Claimed: <b class="mono">{_e(r.claimed_display)}</b></span>'
        f'<span>CoinMarketCap: <b class="mono">{_e(r.actual_display)}</b></span>'
        f'<span>Difference: <b class="mono">{_e(r.diff_display)}</b></span>{today}</span>'
        f"</summary><p>{_e(r.rule)}</p>{calls}</details>"
    )


def _section(title: str, items: list[str]) -> str:
    if not items:
        return ""
    lis = "".join(f"<li>{item}</li>" for item in items)
    return f'<section class="card"><b>{_e(title)}</b><ul>{lis}</ul></section>'


def share_description(receipt: Receipt) -> str:
    """The link-preview text: the verdict counts (T3.14), e.g. '1 correct · 4 wrong · …'."""
    if receipt.withheld:
        return f"Result withheld: {receipt.withheld_reason or ''}".rstrip()
    parts = [f"{n} {SHARE_WORD[v]}" for v, n in receipt.summary.items() if n]
    lead = " · ".join(parts) if receipt.results and parts else "No checkable claims found"
    return f"{lead} · checked against CoinMarketCap data"


def _score_row(receipt: Receipt) -> str:
    """The five verdict tiles under the headline (same as the app's scorecard)."""
    if receipt.withheld or not receipt.results:
        return ""
    tiles = "".join(
        f'<div class="tile {cls}"><b>{receipt.summary.get(verdict, 0)}</b>'  # type: ignore[call-overload]
        f"<span>{_e(label)}</span></div>"
        for verdict, (cls, _icon, label) in VERDICT_LABEL.items()
    )
    return f'<div class="score">{tiles}</div>'


def render_receipt(receipt: Receipt, base_url: str) -> str:
    """The full HTML page for one receipt."""
    root = base_url.rstrip("/")
    url = f"{root}/r/{receipt.id}"
    source = f"{_e(receipt.source)} · " if receipt.source else ""
    checked = format_datetime(datetime.fromisoformat(receipt.checked_at))
    meta = (
        f"{source}written {_e(format_date(receipt.written_at))} · checked "
        f"{_e(checked)} · plan {_e(receipt.plan)}"
    )
    desc = _e(share_description(receipt))
    if receipt.withheld:
        body = f"<p><b>Result withheld.</b> {_e(receipt.withheld_reason)}</p>"
    else:
        body = "".join(_result(r) for r in receipt.results) or "<p>No claims to check.</p>"
    quarantined = [
        f"“{_e(q.text)}” <span class='muted'>({_e(', '.join(q.reasons))})</span>"
        for q in receipt.guard.quarantined
    ]
    ex = receipt.extraction
    how = f"Claims extracted by: {_e(ex.extractor)}" + (f" ({_e(ex.model)})" if ex.model else "")
    if ex.fallback_reason:
        how += f" · fell back to rules: {_e(ex.fallback_reason)}"
    dropped = [f"“{_e(d.span)}”: {_e(d.reason)}" for d in ex.dropped]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{ICON}
<title>Receipt: {_e(receipt.headline)}</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Receipts">
<meta property="og:title" content="{_e(receipt.headline)}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{_e(url)}">
<meta property="og:image" content="{_e(root + OG_IMAGE)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Receipts: crypto claims checked against CoinMarketCap data">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{_e(receipt.headline)}">
<meta name="twitter:description" content="{desc}">
<style>{STYLE}</style></head>
<body><main>
<p class="muted">🧾 <a href="/">Receipts</a> · checked against CoinMarketCap data</p>
<h1>{_e(receipt.headline)}</h1>{_score_row(receipt)}<p class="muted">{meta}</p>
{_section("Notes", [_e(n) for n in receipt.notes])}
<section class="card"><blockquote>{_e(receipt.text)}</blockquote></section>
{_section("Removed before checking (possible manipulation)", quarantined)}
<section class="card">{body}</section>
<section class="card muted"><p style="margin:0">{how}</p>
<p style="margin:6px 0 0">Only one step uses an AI model (extracting claims). Every verdict is
computed by plain code from CoinMarketCap data.</p></section>
{_section("Dropped during extraction", dropped)}
<p><a href="/">Check another post →</a></p>
</main></body></html>
"""


def not_found_page() -> str:
    """The 404 page for an unknown receipt id."""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"{ICON}<title>Receipt not found</title><style>{STYLE}</style></head>"
        "<body><main><h1>No receipt with this id.</h1>"
        '<p class="muted">The link may be mistyped, or the receipt was removed.</p></main>'
        "</body></html>"
    )
