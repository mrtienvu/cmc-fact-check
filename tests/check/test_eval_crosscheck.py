"""Cross-check: the pure checkers must reproduce the labelled eval verdicts.

Observations are built straight from the frozen datasets with the same timing plans the
pipeline will use (resolve/timing.py). Claim types not checked yet (P1: rank, altseason, RWA)
are skipped. A mismatch here means a checker or a label is wrong: report it to Tien, never
"fix" a label to make this pass.
"""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from receipts.check import checkers as c
from receipts.check.tolerances import DEFAULTS
from receipts.models import Claim
from receipts.resolve import timing

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "src" / "receipts" / "cmc" / "fixtures"
P1 = {"rank", "altseason", "rwa_avg_price", "rwa_premium"}
DATASETS: dict[str, Any] = {}


def dataset(name: str) -> Any:
    if name not in DATASETS:
        DATASETS[name] = json.loads((FIXTURES / name / "dataset.json").read_text("utf-8"))
    return DATASETS[name]


def dec(x: Any) -> Decimal:
    return Decimal(str(x))


def coin_id(ds: Any, subject: str) -> str:
    rows = [m for m in ds["map"] if m["symbol"].upper() == subject.upper()]
    return str(min(rows, key=lambda m: (m["rank"] is None, m["rank"] or 0))["id"])


def on(series: list[Any], day: date) -> list[Any]:
    return [p for p in series if p["timestamp"].startswith(day.isoformat())]


def daily_pair(series: list[Any], day: date, field: str) -> list[c.Point]:
    rows = on(series, day) + on(series, day + timedelta(days=1))
    return [c.Point(p["timestamp"], dec(p[field])) for p in rows]


def observe(claim: Claim, day: date, ds: Any) -> c.Observation:
    today = date.fromisoformat(ds["meta"]["today"])
    t = claim.type
    if t in ("forecast", "other", "ath") or (t == "fear_greed" and claim.index_source):
        return c.Observation()
    if claim.subject is None and t in ("price", "change", "mcap"):
        return c.Observation(unavailable="unknown_subject")
    plan = (
        timing.change_plan(day, claim.window, today)
        if t == "change" and claim.window
        else timing.day_plan(day, today)
    )
    if plan.mode == "beyond_lookback":
        return c.Observation(unavailable="plan")
    if t in ("price", "mcap"):
        cid = coin_id(ds, claim.subject or "")
        field = "price" if t == "price" else "market_cap"
        now = dec(ds["latest"][cid][field])
        if day == today:
            return c.Observation(points=[c.Point("now", now)])
        if plan.mode == "hourly":
            pts = [c.Point(p["timestamp"], dec(p["price"])) for p in on(ds["hourly"][cid], day)]
        else:
            pts = daily_pair(ds["daily"][cid], day, field)
        return c.Observation(points=pts, today=now)
    if t == "change":
        cid = coin_id(ds, claim.subject or "")
        key = f"percent_change_{claim.window}"
        if day == today:
            return c.Observation(change=dec(ds["latest"][cid][key]))
        days = timing.WINDOW_DAYS[claim.window or "24h"]
        windows = []
        for end in (day, day + timedelta(days=1)):  # T1.20: windows ending D 00:00 and D+1 00:00
            a, b = on(ds["daily"][cid], end - timedelta(days=days)), on(ds["daily"][cid], end)
            if a and b:
                windows.append(
                    (
                        c.Point(a[0]["timestamp"], dec(a[0]["price"])),
                        c.Point(b[0]["timestamp"], dec(b[0]["price"])),
                    )
                )
        return c.Observation(change_windows=windows, today=dec(ds["latest"][cid][key]))
    if t in ("total_mcap", "btc_dominance"):
        field = "total_market_cap" if t == "total_mcap" else "btc_dominance"
        now = dec(ds["global"]["latest"][field])
        if day == today:
            return c.Observation(points=[c.Point("now", now)])
        return c.Observation(points=daily_pair(ds["global"]["daily"], day, field), today=now)
    # fear_greed (CMC)
    latest = ds["fear_greed"]["latest"]
    if day == today:
        return c.Observation(
            points=[c.Point("now", dec(latest["value"]))],
            classification=latest["value_classification"],
        )
    ts = str(int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()))
    row = next(p for p in ds["fear_greed"]["daily"] if str(p["timestamp"]) == ts)
    return c.Observation(
        points=[c.Point(f"{day.isoformat()}T00:00:00Z", dec(row["value"]))],
        classification=row["value_classification"],
        today=dec(latest["value"]),
        today_classification=latest["value_classification"],
    )


def samples() -> list[Any]:
    lines = (ROOT / "eval" / "dataset.jsonl").read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


CASES = [
    (s["id"], i, s, claim)
    for s in samples()
    for i, claim in enumerate(s["expected_claims"])
    if claim["type"] not in P1
]


@pytest.mark.parametrize(
    ("sid", "idx", "sample", "raw"), CASES, ids=[f"{sid}#{i}" for sid, i, _, _ in CASES]
)
def test_checker_matches_label(sid: str, idx: int, sample: Any, raw: Any) -> None:
    ds = dataset(sample.get("fixture", "demo"))
    claim = Claim(**{k: v for k, v in raw.items() if v is not None or k == "subject"})
    day = timing.effective_date(date.fromisoformat(sample["written_at"]), claim.as_of)
    result = c.check_claim(
        claim,
        observe(claim, day, ds),
        DEFAULTS,
        day=day,
        today=date.fromisoformat(ds["meta"]["today"]),
    )
    assert result.verdict == sample["expected_verdicts"][idx], (
        f"{sid}#{idx} {raw['span']!r}: checker={result.verdict} "
        f"label={sample['expected_verdicts'][idx]} actual={result.actual_display} "
        f"diff={result.diff_display}"
    )
