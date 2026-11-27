"""The public receipt page `/r/{id}` (SPEC §8): plain server-rendered HTML, no scripts.

Every string that came from the user, the extractor or CMC goes through `html.escape`
(CLAUDE.md §4.10), and the response carries a CSP that forbids scripts. Wording and colours
follow the prototype (`docs/prototype/index.html`).
"""

from __future__ import annotations

import json
from html import escape

from receipts.formatting import format_date
from receipts.models import CheckResult, Evidence, Receipt

CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'"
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
STYLE = """
:root{--bg:#F3F4F1;--card:#fff;--line:#E1E3DE;--ink:#15171A;--ink2:#3A3F46;--muted:#5A616B;
--accent:#0F6B5C;--ok:#166534;--ok-bg:#DCF3E3;--close:#1E4E8C;--close-bg:#E2ECF9;--old:#8A4B08;
--old-bg:#FDF0D9;--bad:#991B1B;--bad-bg:#FDE4E4;--na:#4B5563;--na-bg:#ECEEF1;
--mono:ui-monospace,'JetBrains Mono',monospace}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/22px Inter,system-ui,sans-serif}main{max-width:820px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;line-height:30px;margin:0 0 6px}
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
"""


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


def render_receipt(receipt: Receipt, base_url: str) -> str:
    """The full HTML page for one receipt."""
    url = f"{base_url.rstrip('/')}/r/{receipt.id}"
    source = f"{_e(receipt.source)} · " if receipt.source else ""
    meta = (
        f"{source}written {_e(format_date(receipt.written_at))} · checked "
        f"{_e(receipt.checked_at)} · plan {_e(receipt.plan)}"
    )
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
<title>Receipt: {_e(receipt.headline)}</title>
<meta property="og:title" content="{_e(receipt.headline)}">
<meta property="og:description" content="Crypto claims checked against CoinMarketCap data.">
<meta property="og:url" content="{_e(url)}">
<style>{STYLE}</style></head>
<body><main>
<p class="muted">🧾 <a href="/">Receipts</a> · checked against CoinMarketCap data</p>
<h1>{_e(receipt.headline)}</h1><p class="muted">{meta}</p>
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
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Receipt not found'
        f"</title><style>{STYLE}</style></head><body><main><h1>No receipt with this id.</h1>"
        '<p class="muted">The link may be mistyped, or the receipt was removed.</p></main>'
        "</body></html>"
    )
