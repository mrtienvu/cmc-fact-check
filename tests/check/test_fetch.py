"""Tests for receipts.check.fetch (MOCK_MODE fixtures + a scripted fake source)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from receipts.check import checkers as c
from receipts.check.fetch import Fetcher
from receipts.check.tolerances import DEFAULTS
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.models import Claim
from receipts.resolve import timing

ROOT = Path(__file__).resolve().parents[2]
P1: set[str] = set()  # every claim type is fetched since T2.4
TODAY = date(2026, 11, 22)


def fetcher(fixture_set: str = "demo") -> Fetcher:
    return Fetcher(cc.build_client(Settings(mock_mode=True, cmc_fixture_set=fixture_set)))


SAMPLES = [
    json.loads(line) for line in (ROOT / "eval" / "dataset.jsonl").read_text("utf-8").splitlines()
]
CASES = [
    (s, i, cl) for s in SAMPLES for i, cl in enumerate(s["expected_claims"]) if cl["type"] not in P1
]


@pytest.mark.parametrize(
    ("sample", "idx", "raw"), CASES, ids=[f"{s['id']}#{i}" for s, i, _ in CASES]
)
async def test_fetch_plus_checkers_reproduce_labels(sample: Any, idx: int, raw: Any) -> None:
    claim = Claim(**{k: v for k, v in raw.items() if v is not None or k == "subject"})
    day = timing.effective_date(date.fromisoformat(sample["written_at"]), claim.as_of)
    f = fetcher(sample.get("fixture", "demo"))
    today = f.client.fixtures.today  # each fixture set has its own "today"
    obs = await f.observe(claim, day, today)
    result = c.check_claim(claim, obs, DEFAULTS, day=day, today=today)
    assert result.verdict == sample["expected_verdicts"][idx], (
        f"{sample['id']}#{idx}: {result.verdict} vs label; {result.actual_display}"
    )
    if result.verdict != "cant_check":
        assert obs.evidence, "every number shown carries evidence"


def claim(**kw: Any) -> Claim:
    base: dict[str, Any] = {
        "span": "x",
        "type": "price",
        "subject": "BTC",
        "value": 1,
        "unit": "usd",
    }
    return Claim(**(base | kw))


async def test_no_fetch_types_make_no_calls() -> None:
    f = fetcher()
    for cl in (
        claim(type="forecast"),
        claim(type="other"),
        claim(type="fear_greed", subject=None, unit="index", index_source="CNN"),
    ):
        assert await f.observe(cl, TODAY, TODAY) == c.Observation()


async def test_cmc_named_index_is_fetched() -> None:
    obs = await fetcher().observe(
        claim(type="fear_greed", subject=None, unit="index", index_source="CoinMarketCap"),
        TODAY,
        TODAY,
    )
    assert obs.points[0].value == 38
    assert obs.classification == "Fear"


async def test_unknown_or_missing_subject() -> None:
    f = fetcher()
    assert (await f.observe(claim(subject=None), TODAY, TODAY)).unavailable == "unknown_subject"
    missing = await f.observe(claim(subject="NOPE"), TODAY, TODAY)
    assert missing.unavailable == "unknown_subject"
    assert missing.evidence[0].endpoint == "/v1/cryptocurrency/map"


@pytest.mark.parametrize("ctype", ["price", "fear_greed", "total_mcap"])
async def test_future_and_beyond_lookback(ctype: str) -> None:
    kw: dict[str, Any] = {"type": ctype}
    if ctype != "price":
        kw |= {"subject": None, "unit": "index" if ctype == "fear_greed" else "usd"}
    f = fetcher()
    assert (await f.observe(claim(**kw), date(2026, 12, 1), TODAY)).unavailable == "no_data"
    old = "no_data" if ctype == "fear_greed" else "plan"  # F&G: no 12-month limit, ~500 days
    assert (await f.observe(claim(**kw), date(2024, 1, 1), TODAY)).unavailable == old


async def test_change_beyond_lookback_and_missing_points() -> None:
    f = fetcher()
    ch = claim(type="change", unit="pct", window="7d")
    assert (await f.observe(ch, date(2024, 1, 1), TODAY)).unavailable == "plan"
    # demo daily history starts 2026-10-18: a 30d change on 2026-10-25 has no start point
    old = claim(type="change", unit="pct", window="30d")
    assert (await f.observe(old, date(2026, 10, 25), TODAY)).unavailable == "no_data"


async def test_fear_greed_day_missing_from_history() -> None:
    # demo F&G history covers 35 days; 2026-09-30 is within 365 days but not in it
    fg = claim(type="fear_greed", subject=None, unit="index")
    assert (await fetcher().observe(fg, date(2026, 9, 30), TODAY)).unavailable == "no_data"


# ---------------------------------------------------------------- scripted fake source


class Script:
    """FixtureSource returning canned bodies per path (or raising-like error replies)."""

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        reply = self.routes.get(path)
        if isinstance(reply, tuple):
            return reply
        if reply is None:
            return 404, {"status": {"error_code": 404, "error_message": "none"}}
        return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": reply}


MAP = [{"id": 1, "symbol": "BTC", "name": "Bitcoin", "rank": 1}]


def scripted(**routes: Any) -> Fetcher:
    base: dict[str, Any] = {"/v1/cryptocurrency/map": MAP}
    client = cc.CmcClient(Settings(mock_mode=True), fixtures=Script(base | routes))
    return Fetcher(client)


async def test_plan_error_and_outage_become_unavailable() -> None:
    plan = scripted(
        **{
            "/v3/cryptocurrency/quotes/latest": (
                403,
                {"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}},
            )
        }
    )
    obs = await plan.observe(claim(), TODAY, TODAY)
    assert obs.unavailable == "plan"
    assert [e.endpoint for e in obs.evidence] == ["/v1/cryptocurrency/map"]
    down = scripted()  # quotes/latest → 404 → CmcUnavailable
    assert (await down.observe(claim(), TODAY, TODAY)).unavailable == "no_data"


async def test_latest_without_values_is_no_data() -> None:
    f = scripted(
        **{
            "/v3/cryptocurrency/quotes/latest": [
                {"id": 1, "quote": [{"symbol": "EUR", "price": 1}]}
            ],
            "/v1/global-metrics/quotes/latest": {"quote": "bad"},
            "/v3/fear-and-greed/latest": {},
        }
    )
    assert (await f.observe(claim(), TODAY, TODAY)).unavailable == "no_data"
    total = claim(type="total_mcap", subject=None)
    assert (await f.observe(total, TODAY, TODAY)).unavailable == "no_data"
    fg = claim(type="fear_greed", subject=None, unit="index")
    assert (await f.observe(fg, TODAY, TODAY)).unavailable == "no_data"


async def test_history_shapes_and_gaps() -> None:
    hist = {
        "1": [
            {
                "quotes": [
                    {"timestamp": "2026-11-17T00:00:00.000Z", "quote": {"USD": {"price": 65000}}},
                    {"timestamp": "2026-11-17T01:00:00.000Z", "quote": {"USD": {"price": None}}},
                    {"timestamp": "2026-11-18T00:00:00.000Z", "quote": {"USD": {"price": 64000}}},
                ]
            }
        ]
    }
    f = scripted(
        **{
            "/v3/cryptocurrency/quotes/latest": [
                {"id": 1, "quote": {"USD": {"price": 60000, "percent_change_24h": 1.0}}}
            ],
            "/v3/cryptocurrency/quotes/historical": hist,
            "/v1/global-metrics/quotes/latest": {"btc_dominance": 58},
            "/v1/global-metrics/quotes/historical": {
                "quotes": [
                    {"timestamp": "2026-11-17T00:00:00.000Z", "btc_dominance": None},
                    {"timestamp": "2026-11-18T00:00:00.000Z", "btc_dominance": 59.2},
                ]
            },
            "/v3/fear-and-greed/latest": {"value": 8, "value_classification": "Extreme fear"},
            "/v3/fear-and-greed/historical": [{"timestamp": "1795046400", "value": None}],
        }
    )
    price = await f.observe(claim(), date(2026, 11, 17), TODAY)  # hourly plan: D only
    assert [p.value for p in price.points] == [65000]
    assert price.today == 60000
    # the 24h of 17 Nov: 17 Nov 00:00 → 18 Nov 00:00 (T1.20)
    ch = await f.observe(claim(type="change", unit="pct", window="24h"), date(2026, 11, 17), TODAY)
    # only the window ending 18 Nov 00:00 has both points (16 Nov is missing)
    assert [(a.value, b.value) for a, b in ch.change_windows] == [(65000, 64000)]
    dom = await f.observe(
        claim(type="btc_dominance", subject=None, unit="pct"), date(2026, 11, 17), TODAY
    )
    assert [p.value for p in dom.points] == [Decimal("59.2")]
    fg = claim(type="fear_greed", subject=None, unit="index")
    assert (await f.observe(fg, date(2026, 11, 19), TODAY)).unavailable == "no_data"


async def test_change_with_missing_price_and_bad_history() -> None:
    hist = {
        "1": {
            "quotes": [
                {"timestamp": "2026-11-17T00:00:00.000Z", "quote": {"USD": {"price": None}}},
                {"timestamp": "2026-11-18T00:00:00.000Z", "quote": {"USD": {"price": 1}}},
            ]
        }
    }
    f = scripted(
        **{"/v3/cryptocurrency/quotes/latest": [], "/v3/cryptocurrency/quotes/historical": hist}
    )
    ch = claim(type="change", unit="pct", window="24h")
    assert (await f.observe(ch, date(2026, 11, 17), TODAY)).unavailable == "no_data"
    bad = scripted(
        **{
            "/v3/cryptocurrency/quotes/latest": [],
            "/v3/cryptocurrency/quotes/historical": ["not", "a", "map"],
        }
    )
    assert (await bad.observe(claim(), date(2026, 11, 17), TODAY)).points == []
    assert (await bad.observe(ch, date(2026, 11, 18), TODAY)).unavailable == "no_data"


# ---------------------------------------------------------------- RWA


def rwa(**kw: Any) -> Claim:
    base: dict[str, Any] = {"type": "rwa_avg_price", "subject": "GOLD", "value": 2650}
    return claim(**(base | kw))


async def test_rwa_latest_brings_average_and_tokens() -> None:
    obs = await fetcher().observe(rwa(type="rwa_premium", issuer="H", unit="pct"), TODAY, TODAY)
    assert obs.points[0].value == Decimal("2651.8")
    assert [t.issuer for t in obs.rwa_tokens] == ["Issuer F", "Issuer G", "Issuer H"]
    assert [e.endpoint for e in obs.evidence] == [
        "/v5/real-world-assets/map",
        "/v5/real-world-assets/quotes/latest",
    ]


async def test_rwa_real_gold_premium_and_past_average() -> None:
    f = fetcher("real-2026-11-22")
    cl = rwa(type="rwa_premium", issuer="Comtech Gold", value=-1, unit="pct")
    obs = await f.observe(cl, TODAY, TODAY)
    r = c.check_claim(cl, obs, DEFAULTS, day=TODAY, today=TODAY)
    assert r.verdict == "correct"
    assert "priced per gram" in r.rule
    vnx = rwa(type="rwa_premium", issuer="VNX", value=0, unit="pct")
    vr = c.check_claim(vnx, await f.observe(vnx, TODAY, TODAY), DEFAULTS, day=TODAY, today=TODAY)
    assert (vr.verdict, vr.reason) == ("cant_check", "no_data")
    past = await f.observe(rwa(value=4100), date(2026, 10, 25), TODAY)
    assert [p.ts[:10] for p in past.points] == ["2026-10-25", "2026-10-26"]  # D and D+1 00:00
    assert past.evidence[-1].params["time_start"] == "2026-10-25T00:00:00Z"  # RWA: inclusive
    assert past.today is not None
    assert past.evidence[-1].endpoint == "/v5/real-world-assets/quotes/historical"


async def test_rwa_unavailable_paths() -> None:
    f = fetcher()
    assert (await f.observe(rwa(subject=None), TODAY, TODAY)).unavailable == "unknown_subject"
    nope = await f.observe(rwa(subject="NOPE"), TODAY, TODAY)
    assert nope.unavailable == "unknown_subject"
    assert nope.evidence[0].endpoint == "/v5/real-world-assets/map"
    old_premium = rwa(type="rwa_premium", issuer="H", unit="pct", value=2)
    assert (await f.observe(old_premium, date(2026, 11, 20), TODAY)).unavailable == "no_data"
    assert (await f.observe(rwa(), date(2024, 1, 1), TODAY)).unavailable == "plan"


async def test_rwa_odd_shapes_are_no_data() -> None:
    rmap = {"rwa_assets": [{"rwa_id": 1, "symbol": "GOLD", "name": "Gold"}]}
    f = scripted(
        **{
            "/v5/real-world-assets/map": rmap,
            "/v5/real-world-assets/quotes/latest": {"rwa_assets": [{"rwa_id": 1}, "junk"]},
            "/v5/real-world-assets/quotes/historical": ["not", "a", "map"],
        }
    )
    assert (await f.observe(rwa(), TODAY, TODAY)).unavailable == "no_data"
    past = await f.observe(rwa(), date(2026, 11, 20), TODAY)
    assert (past.points, past.today) == ([], None)
    g = scripted(
        **{
            "/v5/real-world-assets/map": rmap,
            "/v5/real-world-assets/quotes/latest": {},
            "/v5/real-world-assets/quotes/historical": {
                "rwa_assets": [
                    {
                        "rwa_id": 1,
                        "quotes": [
                            {"timestamp": "2026-11-20T00:00:00.000Z"},
                            {
                                "timestamp": "2026-11-21T00:00:00.000Z",
                                "average_tokenized_price": 2600,
                            },
                        ],
                    }
                ]
            },
        }
    )
    hist = await g.observe(rwa(), date(2026, 11, 20), TODAY)
    assert ([p.value for p in hist.points], hist.today) == ([2600], None)


# ---------------------------------------------------------------- snapshot fallback (T1.11b)

PLAN_REPLY = (403, {"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}})
RWA_MAP = {"rwa_assets": [{"rwa_id": 1, "symbol": "GOLD", "name": "Gold"}]}


def ev(call_id: int, endpoint: str = "/v3/cryptocurrency/quotes/latest") -> dict[str, Any]:
    return {
        "endpoint": endpoint,
        "params": {"id": "1"},
        "fetched_at": "2026-11-20T10:00:05+00:00",
        "served_from": "live",
        "credits": 1,
        "call_id": call_id,
    }


def seeded() -> Any:
    from receipts.store import db

    conn = db.connect(":memory:")
    coin = [
        ("2026-11-20T09:00:00Z", 62000, 1.5),
        ("2026-11-20T10:00:00Z", 63000, 2.0),
        ("2026-11-20T11:00:00Z", 64000, 2.5),
        ("2026-11-22T13:00:00Z", 60000, -1.0),
        ("2026-11-22T14:00:00Z", 60500, -0.5),
    ]
    for n, (ts, price, ch) in enumerate(coin, start=1):
        usd = {"price": price, "market_cap": price * 2e7, "percent_change_7d": ch}
        db.save_snapshot(conn, "coin", "1", ts, {"data": {"id": 1, "usd": usd}, "evidence": ev(n)})
    gl = {"btc_dominance": 58.1, "quote": {"USD": {"total_market_cap": 2.1e12}}}
    db.save_snapshot(conn, "global", "", "2026-11-20T10:00:00Z", {"data": gl, "evidence": ev(9)})
    db.save_snapshot(
        conn, "global", "", "2026-11-21T10:00:00Z", {"data": {"quote": []}, "evidence": ev(10)}
    )
    fg = {"value": 12, "value_classification": "Extreme fear"}
    db.save_snapshot(
        conn, "fear_greed", "", "2026-11-20T10:00:00Z", {"data": fg, "evidence": ev(11)}
    )
    rwa = {"rwa_id": 1, "average_tokenized_price": 3544.4}
    db.save_snapshot(conn, "rwa", "1", "2026-11-22T14:00:00Z", {"data": rwa, "evidence": ev(12)})
    return conn


def blocked(conn: Any) -> Fetcher:
    """Map endpoints work; every paid endpoint answers with a plan error."""
    routes: dict[str, Any] = {"/v5/real-world-assets/map": RWA_MAP}
    for path in (
        "/v3/cryptocurrency/quotes/latest",
        "/v3/cryptocurrency/quotes/historical",
        "/v1/global-metrics/quotes/latest",
        "/v3/fear-and-greed/latest",
        "/v5/real-world-assets/quotes/latest",
    ):
        routes[path] = PLAN_REPLY
    client = cc.CmcClient(
        Settings(mock_mode=True), fixtures=Script({"/v1/cryptocurrency/map": MAP} | routes)
    )
    return Fetcher(client, conn=conn)


async def test_snapshot_fallback_past_price_today_and_outdated() -> None:
    f = blocked(seeded())
    obs = await f.observe(claim(value=63000), date(2026, 11, 20), TODAY)
    assert [p.value for p in obs.points] == [62000, 63000, 64000]
    assert obs.today == 60500  # the latest snapshot of "today"
    snap_ev = [e for e in obs.evidence if e.served_from == "snapshot"]
    assert [e.call_id for e in snap_ev] == [1, 2, 3, 5]
    assert all(e.credits == 0 for e in snap_ev)
    r = c.check_claim(claim(value=63000), obs, DEFAULTS, day=date(2026, 11, 20), today=TODAY)
    assert r.verdict == "outdated"
    assert "day range $62,000.00" in r.actual_display
    now = await f.observe(claim(value=60500), TODAY, TODAY)
    assert ([p.value for p in now.points], now.today) == ([60500], None)


async def test_snapshot_fallback_other_types() -> None:
    f = blocked(seeded())
    d = date(2026, 11, 20)
    mcap = await f.observe(claim(type="mcap", value=1), d, TODAY)
    assert mcap.points[0].value == 62000 * 2e7
    ch = await f.observe(claim(type="change", unit="pct", window="7d"), d, TODAY)
    assert ch.change == Decimal("1.5")  # the snapshot nearest 00:00 of D
    total = await f.observe(claim(type="total_mcap", subject=None), d, TODAY)
    assert total.points[0].value == Decimal("2.1E12")
    dom = await f.observe(claim(type="btc_dominance", subject=None, unit="pct"), d, TODAY)
    assert dom.points[0].value == Decimal("58.1")
    fg = await f.observe(claim(type="fear_greed", subject=None, unit="index"), d, TODAY)
    assert (fg.points[0].value, fg.classification) == (12, "Extreme fear")
    gold = await f.observe(claim(type="rwa_avg_price", subject="GOLD"), TODAY, TODAY)
    assert gold.points[0].value == Decimal("3544.4")


async def test_snapshot_fallback_misses_stay_plan() -> None:
    conn = seeded()
    f = blocked(conn)
    no_day = await f.observe(claim(), date(2026, 11, 19), TODAY)
    assert (no_day.unavailable, no_day.points) == ("plan", [])
    bad_value = await f.observe(claim(type="total_mcap", subject=None), date(2026, 11, 21), TODAY)
    assert bad_value.unavailable == "plan"  # the only snapshot that day has no value
    premium = claim(type="rwa_premium", subject="GOLD", issuer="H", unit="pct")
    assert (await f.observe(premium, TODAY, TODAY)).unavailable == "plan"
    silver = claim(type="rwa_avg_price", subject="SILVER")
    assert (await f.observe(silver, TODAY, TODAY)).unavailable == "unknown_subject"
    no_db = blocked(None)
    assert (await no_db.observe(claim(), date(2026, 11, 20), TODAY)).unavailable == "plan"
    beyond = await f.observe(claim(), date(2024, 1, 1), TODAY)
    assert beyond.unavailable == "plan"


async def test_snapshot_zero_value_counts() -> None:
    from receipts.store import db

    conn = db.connect(":memory:")
    usd = {"percent_change_24h": 0}
    db.save_snapshot(
        conn, "coin", "1", "2026-11-22T13:00:00Z", {"data": {"usd": usd}, "evidence": ev(1)}
    )
    obs = await blocked(conn).observe(claim(type="change", unit="pct", window="24h"), TODAY, TODAY)
    assert (obs.change, obs.unavailable) == (Decimal(0), None)


async def test_snapshot_key_survives_resolver_errors() -> None:
    from receipts.resolve.entities import EntityResolver

    class Broken(EntityResolver):
        async def coin(self, subject: str) -> Any:
            raise cc.CmcUnavailable("map down")

    client = cc.CmcClient(Settings(mock_mode=True), fixtures=Script({}))
    f = Fetcher(client, resolver=Broken(client))
    assert await f._snapshot_key(claim()) is None


def test_fixture_snapshots_are_ignored_outside_mock_mode() -> None:
    from receipts.store import db

    conn = db.connect(":memory:")
    fixture_ev = ev(1) | {"served_from": "fixture"}
    for ts, evidence in (("2026-11-22T13:00:00Z", fixture_ev), ("2026-11-22T14:00:00Z", ev(2))):
        payload = {"data": {"usd": {"price": 1}}, "evidence": evidence}
        db.save_snapshot(conn, "coin", "1", ts, payload)
    # no calls are made: only the snapshot filter is exercised
    live = Fetcher(cc.CmcClient(Settings(mock_mode=False)), conn=conn)
    mock = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=Script({})), conn=conn)
    assert [r["taken_at"] for r in live._snapshots(conn, ("coin", "1"), TODAY)] == [
        "2026-11-22T14:00:00Z"
    ]
    assert len(mock._snapshots(conn, ("coin", "1"), TODAY)) == 2


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (
            (429, {"status": {"error_code": 1008, "error_message": "Wait 60 seconds"}}),
            "rate_limited",
        ),
        ((503, {"status": {"error_code": 503, "error_message": "down"}}), "cmc_unavailable"),
        ((400, {"status": {"error_code": 400, "error_message": "bad"}}), "no_data"),
    ],
)
async def test_honest_reasons(reply: Any, reason: str) -> None:
    f = scripted(**{"/v3/cryptocurrency/quotes/latest": reply})
    obs = await f.observe(claim(), TODAY, TODAY)
    assert obs.unavailable == reason
    r = c.check_claim(claim(), obs, DEFAULTS, day=TODAY, today=TODAY)
    assert (r.verdict, r.reason) == ("cant_check", reason)
    assert r.rule == c.UNAVAILABLE_RULES[reason]


@pytest.mark.parametrize(
    "failure",
    [
        (429, {"status": {"error_code": 1008, "error_message": "Wait 60 seconds"}}),
        (503, {"status": {"error_code": 503, "error_message": "down"}}),  # outage (2026-11-27)
    ],
    ids=["rate_limit", "outage"],
)
async def test_rate_limit_and_outage_fall_back_to_a_snapshot(failure: Any) -> None:
    from receipts.store import db

    conn = db.connect(":memory:")
    payload = {"data": {"usd": {"price": 60500}}, "evidence": ev(1)}
    db.save_snapshot(conn, "coin", "1", "2026-11-22T14:00:00Z", payload)
    client = cc.CmcClient(
        Settings(mock_mode=True),
        fixtures=Script(
            {"/v1/cryptocurrency/map": MAP, "/v3/cryptocurrency/quotes/latest": failure}
        ),
    )
    obs = await Fetcher(client, conn=conn).observe(claim(), TODAY, TODAY)
    assert [p.value for p in obs.points] == [60500]


class Counting(Script):
    def __init__(self, routes: dict[str, Any]) -> None:
        super().__init__(routes)
        self.paths: list[str] = []

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        self.paths.append(path)
        return super().respond(path, params)


@pytest.mark.parametrize(
    ("cl", "day"),
    [
        (claim(), date(2026, 12, 1)),
        (claim(), date(2024, 1, 1)),
        (claim(type="change", unit="pct", window="7d"), date(2024, 1, 1)),
        (claim(type="total_mcap", subject=None), date(2026, 12, 1)),
        (claim(type="fear_greed", subject=None, unit="index"), date(2026, 12, 1)),
    ],
)
async def test_no_credit_spent_for_dates_we_cannot_check(cl: Claim, day: date) -> None:
    source = Counting({"/v1/cryptocurrency/map": MAP})
    f = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=source))
    obs = await f.observe(cl, day, TODAY)
    assert obs.unavailable in ("no_data", "plan")
    assert set(source.paths) <= {"/v1/cryptocurrency/map"}  # map is free


async def test_fear_greed_history_beyond_a_year() -> None:
    day = date(2025, 10, 1)  # ~417 days back: older than the crypto lookback
    ts = str(int(datetime(2025, 10, 1, tzinfo=UTC).timestamp()))
    f = scripted(
        **{
            "/v3/fear-and-greed/latest": {"value": 38, "value_classification": "Fear"},
            "/v3/fear-and-greed/historical": [{"timestamp": ts, "value": 71}],
        }
    )
    fg = claim(type="fear_greed", subject=None, unit="index")
    obs = await f.observe(fg, day, TODAY)
    assert obs.points[0].value == 71
    too_old = await f.observe(fg, date(2025, 6, 1), TODAY)  # > 500 days of history
    assert too_old.unavailable == "no_data"


async def test_recent_past_mcap_falls_back_to_daily_when_hourly_has_no_market_cap() -> None:
    # T1.22: the frozen hourly points hold price only; a past mcap within 30 days must still
    # be checked (rule A with the daily D and D+1 00:00 points), not end as no_data.
    f = fetcher()
    d = date(2026, 11, 20)
    obs = await f.observe(claim(type="mcap", value=1), d, TODAY)
    assert len(obs.points) == 2
    assert [p.ts[:10] for p in obs.points] == ["2026-11-20", "2026-11-21"]
    assert all(p.value > 0 for p in obs.points)
    params = [e.params.get("interval") for e in obs.evidence if "historical" in e.endpoint]
    assert params == ["1h", "daily"]  # tried hourly first, then the daily points
    price = await f.observe(claim(value=1), d, TODAY)
    assert len(price.points) == 24  # price still uses the hourly points


async def test_rank_today_from_quotes_latest() -> None:
    obs = await fetcher().observe(claim(type="rank", unit="rank", subject="SOL"), TODAY, TODAY)
    assert [p.value for p in obs.points] == [5]
    assert obs.evidence[-1].endpoint == "/v3/cryptocurrency/quotes/latest"


async def test_rank_past_without_snapshots_is_no_data_and_costs_nothing() -> None:
    f = fetcher()
    rank = claim(type="rank", unit="rank", subject="SOL")
    obs = await f.observe(rank, date(2026, 11, 20), TODAY)
    assert obs.unavailable == "no_data"
    assert all(e.credits == 0 for e in obs.evidence)  # only the free map lookup
    future = await f.observe(rank, date(2026, 11, 30), TODAY)
    assert future.unavailable == "no_data"
    unknown = await f.observe(claim(type="rank", unit="rank", subject="NOPE"), TODAY, TODAY)
    assert unknown.unavailable == "unknown_subject"
    missing = await f.observe(claim(type="rank", unit="rank", subject=None), TODAY, TODAY)
    assert missing.unavailable == "unknown_subject"


async def test_rank_past_from_snapshots() -> None:
    from receipts.store import db

    conn = db.connect(":memory:")
    for n, (ts, rank) in enumerate(
        [("2026-11-20T09:00:00Z", 6), ("2026-11-20T15:00:00Z", 5), ("2026-11-22T10:00:00Z", 4)],
        start=1,
    ):
        data = {"id": 5426, "symbol": "SOL", "cmc_rank": rank, "usd": {"price": 1}}
        db.save_snapshot(conn, "coin", "5426", ts, {"data": data, "evidence": ev(n)})
    f = Fetcher(fetcher().client, conn=conn)
    obs = await f.observe(claim(type="rank", unit="rank", subject="SOL"), date(2026, 11, 20), TODAY)
    assert [p.value for p in obs.points] == [6, 5]
    assert obs.today == 4
    assert [e.served_from for e in obs.evidence][-3:] == ["snapshot"] * 3
    r = c.check_claim(
        claim(type="rank", unit="rank", subject="SOL", value=5),
        obs,
        DEFAULTS,
        day=date(2026, 11, 20),
        today=TODAY,
    )
    assert r.verdict == "correct"  # #5 on the 20th; today #4 is within ±1, so not outdated


def alt(value: int = 50) -> Claim:
    return claim(type="altseason", unit="index", subject=None, value=value)


async def test_altseason_today_and_past() -> None:
    f = fetcher()
    now = await f.observe(alt(), TODAY, TODAY)
    assert [p.value for p in now.points] == [43]
    past = await f.observe(alt(), date(2026, 11, 16), TODAY)
    assert [p.ts[:10] for p in past.points] == ["2026-11-16", "2026-11-17"]
    assert past.today == 43
    hist = [e for e in past.evidence if e.endpoint.endswith("/historical")]
    assert hist[0].params == {"timeframe": "7d"}


@pytest.mark.parametrize(
    ("day", "timeframe"),
    [
        (date(2026, 11, 16), "7d"),  # 6 days back
        (date(2026, 11, 15), "30d"),
        (date(2026, 10, 24), "30d"),  # 29 days back
        (date(2026, 10, 23), "90d"),
    ],
)
async def test_altseason_picks_the_shortest_timeframe(day: date, timeframe: str) -> None:
    obs = await fetcher().observe(alt(), day, TODAY)
    hist = [e for e in obs.evidence if e.endpoint.endswith("/historical")]
    assert hist[0].params == {"timeframe": timeframe}


@pytest.mark.parametrize("day", [date(2026, 8, 1), date(2026, 11, 23)])
async def test_altseason_beyond_90_days_or_future_is_no_data(day: date) -> None:
    obs = await fetcher().observe(alt(), day, TODAY)
    assert obs.unavailable == "no_data"
    assert obs.evidence == []  # decided before any credit is spent


async def test_altseason_missing_value_is_no_data() -> None:
    f = fetcher()
    f.client.fixtures.ds["altseason"]["latest"] = {}
    assert (await f.observe(alt(), TODAY, TODAY)).unavailable == "no_data"


async def test_rank_today_missing_cmc_rank_is_no_data() -> None:
    f = fetcher()
    del f.client.fixtures.ds["latest"]["5426"]["cmc_rank"]
    rank = claim(type="rank", unit="rank", subject="SOL")
    assert (await f.observe(rank, TODAY, TODAY)).unavailable == "no_data"


# ------------------------------------------------------------------ T2.10b all-time high

PERF = "/v2/cryptocurrency/price-performance-stats/latest"
ATH_DATA = {
    "1": {
        "id": 1,
        "periods": {
            "all_time": {
                "high_timestamp": "2025-10-06T18:59:00.000Z",
                "quote": {
                    "USD": {"high": 126198.0696, "high_timestamp": "2025-10-06T19:00:00.000Z"}
                },
            }
        },
    }
}


def on_plan(plan: str, **routes: Any) -> tuple[Fetcher, Script]:
    script = Script({"/v1/cryptocurrency/map": MAP} | routes)
    client = cc.CmcClient(Settings(mock_mode=True, cmc_plan=plan), fixtures=script)
    return Fetcher(client), script


async def test_ath_on_startup_reads_price_performance_stats() -> None:
    f, _ = on_plan("startup", **{PERF: ATH_DATA})
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert obs.unavailable is None
    assert [(p.ts, p.value) for p in obs.points] == [
        ("2025-10-06T19:00:00.000Z", Decimal("126198.0696"))
    ]
    assert [e.endpoint for e in obs.evidence] == ["/v1/cryptocurrency/map", PERF]
    assert obs.evidence[-1].params == {"id": "1"}


async def test_ath_on_basic_spends_no_call() -> None:
    f, script = on_plan("basic", **{PERF: ATH_DATA})
    calls: list[str] = []
    original = script.respond
    script.respond = lambda path, params: calls.append(path) or original(path, params)  # type: ignore[method-assign]
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert (obs.unavailable, obs.evidence, calls) == ("plan", [], [])


@pytest.mark.parametrize(
    ("reply", "subject", "reason"),
    [
        ((403, {"status": {"error_code": 1006, "error_message": "plan"}}), "BTC", "plan"),
        ({}, "BTC", "no_data"),  # no ATH data for this coin
        ({"1": {"periods": {"all_time": {"quote": {"USD": {}}}}}}, "BTC", "no_data"),
        (ATH_DATA, "NOPE", "unknown_subject"),
        (ATH_DATA, None, "unknown_subject"),
    ],
)
async def test_ath_unavailable(reply: Any, subject: str | None, reason: str) -> None:
    f, _ = on_plan("startup", **{PERF: reply})
    obs = await f.observe(claim(type="ath", subject=subject, value=126000), TODAY, TODAY)
    assert obs.unavailable == reason


# ------------------------------------------------------------------ T2.10c ATH from snapshots

LATEST_BTC = [{"id": 1, "symbol": "BTC", "quote": [{"symbol": "USD", "price": 59858.79}]}]


def ath_snapshot(conn: Any, taken_at: str = "2026-12-10T03:00:00Z", served: str = "live") -> None:
    from receipts.store import db

    data = {"symbol": "BTC", "high": 126198.0696, "high_timestamp": "2025-10-06T19:00:00.000Z"}
    evidence = {
        "endpoint": PERF,
        "params": {"id": "1"},
        "fetched_at": "2026-12-10T03:00:02+00:00",
        "served_from": served,
        "credits": 1,
        "call_id": 9,
    }
    db.save_snapshot(conn, "ath", "1", taken_at, {"data": data, "evidence": evidence})


def basic_with_db(**routes: Any) -> tuple[Fetcher, Any]:
    from receipts.store import db

    conn = db.connect(":memory:")
    script = Script({"/v1/cryptocurrency/map": MAP} | routes)
    client = cc.CmcClient(Settings(mock_mode=True, cmc_plan="basic"), fixtures=script)
    return Fetcher(client, conn=conn), conn


async def test_ath_on_basic_uses_the_latest_snapshot_and_the_price_now() -> None:
    f, conn = basic_with_db(**{"/v3/cryptocurrency/quotes/latest": LATEST_BTC})
    ath_snapshot(conn, "2026-12-09T10:00:00Z")
    ath_snapshot(conn, "2026-12-10T03:00:00Z")
    day = date(2026, 12, 15)  # judging: after the Startup plan ended
    obs = await f.observe(claim(type="ath", value=126000), day, day)
    assert obs.unavailable is None
    assert [(p.ts, p.value) for p in obs.points] == [
        ("2025-10-06T19:00:00.000Z", Decimal("126198.0696"))
    ]
    assert (obs.as_of, obs.today) == ("2026-12-10T03:00:00Z", Decimal("59858.79"))
    assert [(e.endpoint, e.served_from) for e in obs.evidence] == [
        (PERF, "snapshot"),  # no ATH call on Basic: the saved one, then the price now
        ("/v3/cryptocurrency/quotes/latest", "fixture"),
    ]


async def test_ath_snapshot_without_the_price_now() -> None:
    down = (503, {"status": {"error_code": 503, "error_message": "down"}})
    f, conn = basic_with_db(**{"/v3/cryptocurrency/quotes/latest": down})
    ath_snapshot(conn)
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert (obs.unavailable, obs.today, obs.as_of) == (None, None, "2026-12-10T03:00:00Z")


async def test_ath_on_basic_without_a_snapshot_is_plan() -> None:
    f, _ = basic_with_db()
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert obs.unavailable == "plan"


async def test_ath_snapshot_by_symbol_when_the_map_is_down_and_bad_payloads() -> None:
    from receipts.store import db

    down = (503, {"status": {"error_code": 503, "error_message": "down"}})
    f, conn = basic_with_db(**{"/v1/cryptocurrency/map": down})
    ath_snapshot(conn)
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert obs.as_of == "2026-12-10T03:00:00Z"  # found by its saved symbol
    bad = {"data": {"symbol": "ETH", "high": None}, "evidence": {}}
    db.save_snapshot(conn, "ath", "1027", "2026-12-10T03:00:00Z", bad)
    obs = await f.observe(claim(type="ath", subject="ETH", value=1), TODAY, TODAY)
    assert obs.unavailable == "plan"


async def test_live_mode_ignores_fixture_ath_snapshots() -> None:
    from receipts.store import db

    conn = db.connect(":memory:")
    ath_snapshot(conn, served="fixture")
    client = cc.CmcClient(Settings(mock_mode=False, cmc_plan="basic"))
    f = Fetcher(client, conn=conn)
    client._plan, client._plan_at = "basic", client._clock()  # no key/info call
    obs = await f.observe(claim(type="ath", value=126000), TODAY, TODAY)
    assert obs.as_of is None
    await client.aclose()


class HourlyRefused(Script):
    """Daily history answers; an hourly request is past the plan's intraday window."""

    def __init__(self, status: int, error_code: int) -> None:
        super().__init__({})
        self.status, self.error_code, self.intervals = status, error_code, []
        self.respond_daily_as_plan = False

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        if path == "/v1/cryptocurrency/map":
            return 200, {"status": {"error_code": 0, "credit_count": 0}, "data": MAP}
        if path == "/v3/cryptocurrency/quotes/latest":
            usd = {"price": 99_000, "market_cap": 1}
            data = [{"id": 1, "quote": [{"symbol": "USD", "price": 99_000, **usd}]}]
            return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": data}
        self.intervals.append(params["interval"])
        if params["interval"] == "1h" or self.respond_daily_as_plan:
            msg = "Your plan allows 1 month of historical access."
            return self.status, {"status": {"error_code": self.error_code, "error_message": msg}}
        quotes = [
            {"timestamp": f"2026-10-{d}T00:00:00.000Z", "quote": [{"symbol": "USD", "price": p}]}
            for d, p in (("23", 90_000), ("24", 91_000))
        ]
        body = {"1": [{"id": 1, "quotes": quotes}]}
        return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": body}


async def test_hourly_refused_at_the_window_edge_retries_with_daily_points() -> None:
    # #4: a day 30 days back asks hourly from D−1 23:00, which can be past "1 month";
    # the daily D and D+1 00:00 points still answer it
    source = HourlyRefused(400, 400)
    f = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=source))
    obs = await f.observe(claim(value=90_000), date(2026, 10, 23), TODAY)
    assert source.intervals == ["1h", "daily"]
    assert [p.value for p in obs.points] == [90_000, 91_000]
    assert obs.unavailable is None


async def test_plan_refusal_of_daily_points_goes_to_the_fallback() -> None:
    source = HourlyRefused(400, 400)
    f = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=source))
    source.respond_daily_as_plan = True
    obs = await f.observe(claim(value=90_000), date(2026, 9, 1), TODAY)  # a daily-mode day
    assert source.intervals == ["daily"]
    assert obs.unavailable == "plan"  # no snapshot DB: can't check (plan), never a guess


async def test_rate_limit_on_hourly_is_not_retried_as_daily() -> None:
    source = HourlyRefused(429, 1008)
    f = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=source))
    obs = await f.observe(claim(value=90_000), date(2026, 10, 23), TODAY)
    assert source.intervals == ["1h"]
    assert obs.unavailable == "rate_limited"


SHARED_MAP = [
    {"id": 1, "symbol": "PEPE", "name": "Pepe", "rank": 30},
    {"id": 99, "symbol": "PEPE", "name": "Pepe Clone", "rank": 3000},
]
SHARED_NOTE = "PEPE matches 2 coins; using Pepe (rank 30)"


@pytest.mark.parametrize(
    "kind", [{"type": "price"}, {"type": "change", "unit": "pct", "window": "24h"}]
)
async def test_shared_ticker_note_reaches_the_observation(kind: dict[str, Any]) -> None:
    # #7: the receipt must say which coin a ticker several coins share was matched to
    usd = {"price": 97_000, "percent_change_24h": 1, "last_updated": "2026-11-22T12:00:00Z"}
    latest = [{"id": 1, "cmc_rank": 1, "quote": [{"symbol": "USD", **usd}]}]
    routes = {"/v1/cryptocurrency/map": SHARED_MAP, "/v3/cryptocurrency/quotes/latest": latest}
    f = Fetcher(cc.CmcClient(Settings(mock_mode=True), fixtures=Script(routes)))
    obs = await f.observe(claim(subject="PEPE", **kind), TODAY, TODAY)
    assert obs.note == SHARED_NOTE
    rank = await f.observe(claim(type="rank", unit="rank", value=1, subject="PEPE"), TODAY, TODAY)
    assert rank.note == SHARED_NOTE
    single = await scripted(**{"/v3/cryptocurrency/quotes/latest": latest}).observe(
        claim(), TODAY, TODAY
    )
    assert single.note is None


async def test_well_known_tickers_get_no_note() -> None:
    # the demo map has two "BTC" coins; BTC means Bitcoin to everyone, so no note on receipts
    obs = await fetcher().observe(claim(), TODAY, TODAY)
    assert obs.points
    assert obs.note is None
