"""T2.11: the Startup-plan harvest (budget, ATH sweeps, history backfill). No live calls."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from receipts import harvest as h
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.store import db

NOW = datetime(2026, 11, 28, 9, 0, 30, tzinfo=UTC)
PERF = "/v2/cryptocurrency/price-performance-stats/latest"
MAP = "/v1/cryptocurrency/map"


def ok(data: Any, credits: int = 1) -> tuple[int, dict[str, Any]]:
    return 200, {"status": {"error_code": 0, "credit_count": credits}, "data": data}


class Cmc:
    """A scripted CMC: a ranked map of `n` coins and ATH data for whatever ids are asked."""

    def __init__(self, n: int = 600) -> None:
        self.n = n
        self.calls: list[tuple[str, dict[str, str]]] = []

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        self.calls.append((path, params))
        if path == MAP:
            rows = [
                {"id": i, "symbol": f"C{i}", "rank": i, "first_historical_data": "2024-01-01"}
                for i in range(1, self.n + 1)
            ]
            rows.append({"id": 99999, "symbol": "NR", "rank": None})  # unranked: skipped
            return ok(rows[: int(params.get("limit", "5000"))] + rows[-1:], credits=0)
        if path == PERF:
            ids = params["id"].split(",")
            usd = {"high": 10.0, "high_timestamp": "2025-10-06T19:00:00.000Z"}
            data = {
                i: {"symbol": f"C{i}", "periods": {"all_time": {"quote": {"USD": usd}}}}
                for i in ids
            }
            return ok(data, credits=-(-len(ids) // 250))
        return 404, {"status": {"error_code": 404, "error_message": "no route"}}


def client(source: Any, plan: str = "startup") -> cc.CmcClient:
    return cc.CmcClient(Settings(mock_mode=True, cmc_plan=plan), fixtures=source)


# ------------------------------------------------------------------ budget


def test_december_budget_keeps_the_month_under_basic() -> None:
    b = h.december_budget(daily_cap=450)
    assert round(b.basic_days, 2) == 21.86  # 10 Dec 03:22 → 1 Jan 00:00 UTC
    assert b.basic_credits == 9_837  # 450/day while on Basic
    assert b.before_expiry_credits == 15_000 - 9_837 - 1_000  # 4,163
    assert round(b.before_expiry_days, 2) == 9.14
    assert b.per_day_before_expiry == 455
    assert h.december_budget(daily_cap=600).before_expiry_credits == 15_000 - 13_116 - 1_000


def test_ath_sweep_cost() -> None:
    assert h.ath_sweep_credits(1000, every_min=60) == 4 * 24
    assert h.ath_sweep_credits(250, every_min=360) == 4
    assert h.ath_sweep_credits(251, every_min=1440) == 2


def test_plan_text_names_the_numbers() -> None:
    text = h.plan_text(Settings(daily_credit_budget=450), top=1000, every_min=60)
    assert "10 Dec 2026 03:22 UTC" in text
    assert "≈ 455 credits/day" in text
    assert "96 credits/day" in text  # the 1,000-coin ATH sweep, hourly
    assert "DAILY_CREDIT_BUDGET=450" in text


# ------------------------------------------------------------------ ATH sweep


async def test_sweep_saves_every_ranked_coins_ath_in_batches_of_250() -> None:
    conn = db.connect(":memory:")
    source = Cmc()
    report = await h.sweep_ath(client(source), conn, top=600, now=NOW)
    perf = [p for path, p in source.calls if path == PERF]
    assert [len(p["id"].split(",")) for p in perf] == [250, 250, 100]
    assert (report.saved["ath"], report.credits, report.errors) == (600, 3, [])
    saved = db.latest_snapshot(conn, "ath", "600")
    assert saved is not None
    assert saved["taken_at"] == "2026-11-28T09:00:00Z"
    assert db.latest_snapshot(conn, "ath", "99999") is None


async def test_sweep_on_basic_makes_no_call() -> None:
    source = Cmc()
    report = await h.sweep_ath(client(source, "basic"), db.connect(":memory:"), top=10, now=NOW)
    assert source.calls == []
    assert report.errors == ["ath: the key's plan (basic) has no all-time-high data"]


async def test_sweep_reports_a_failing_map() -> None:
    class Down:
        def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
            return 500, {"status": {"error_code": 500, "error_message": "down"}}

    report = await h.sweep_ath(client(Down()), db.connect(":memory:"), top=10, now=NOW)
    assert report.errors[0].startswith("ath: ")


async def test_ath_until_repeats_then_stops_at_the_expiry() -> None:
    clock = [NOW]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock[0] += timedelta(seconds=seconds)

    until = NOW + timedelta(minutes=150)
    reports = await h.ath_until(
        client(Cmc(5)),
        db.connect(":memory:"),
        top=5,
        until=until,
        every_min=60,
        now=lambda: clock[0],
        sleep=sleep,
        log=lambda _: None,
    )
    assert len(reports) == 3  # 09:00, 10:00, 11:00; the 11:30 deadline ends it
    assert slept == [3600, 3600, 1800]


async def test_ath_until_stops_when_the_plan_is_back_on_basic() -> None:
    class Flips(Cmc):
        def __init__(self) -> None:
            super().__init__(5)

    c = client(Flips())
    lines: list[str] = []

    async def downgrade(seconds: float) -> None:
        c.settings = c.settings.model_copy(update={"cmc_plan": "basic"})

    reports = await h.ath_until(
        c,
        db.connect(":memory:"),
        top=5,
        until=NOW + timedelta(days=1),
        every_min=60,
        now=lambda: NOW,
        sleep=downgrade,
        log=lines.append,
    )
    assert len(reports) == 2
    assert reports[-1].saved["ath"] == 0
    assert "back on basic" in lines[-1]


# ------------------------------------------------------------------ CLI


def test_cli_plan_makes_no_calls(capsys: pytest.CaptureFixture[str]) -> None:
    assert h.main(["plan"]) == 0
    assert "Credit plan until the Startup plan ends" in capsys.readouterr().out


def test_cli_refuses_live_jobs_in_mock_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    assert h.main(["ath"]) == 2
    assert "MOCK_MODE" in capsys.readouterr().out


def test_cli_ath_runs_the_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    seen: dict[str, Any] = {}

    async def fake(cl: Any, conn: Any, **kw: Any) -> list[Any]:
        seen.update(kw)
        return []

    monkeypatch.setattr(h, "ath_until", fake)
    assert h.main(["ath", "--top", "300", "--every", "30", "--until", "2026-12-01T00:00Z"]) == 0
    assert (seen["top"], seen["every_min"]) == (300, 30)
    assert seen["until"] == datetime(2026, 12, 1, tzinfo=UTC)


# ------------------------------------------------------------------ T2.11b history backfill

HIST = "/v3/cryptocurrency/quotes/historical"
GHIST = "/v1/global-metrics/quotes/historical"


class History:
    """A scripted CMC for the backfill: 2 ranked coins (one young) and daily history."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []

    @staticmethod
    def day(i: int) -> str:
        return (datetime(2024, 3, 13, tzinfo=UTC) + timedelta(days=i)).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        )

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        self.calls.append((path, params))
        if path == MAP:
            return ok(
                [
                    {
                        "id": 1,
                        "symbol": "BTC",
                        "name": "Bitcoin",
                        "rank": 1,
                        "first_historical_data": "2010-07-13T00:05:00.000Z",
                    },
                    {
                        "id": 7,
                        "symbol": "NEW",
                        "name": "Newcoin",
                        "rank": 2,
                        "first_historical_data": "2025-12-20T00:00:00.000Z",
                    },
                    {
                        "id": 8,
                        "symbol": "NOW",
                        "name": "Nowcoin",
                        "rank": 3,
                        "first_historical_data": "2026-03-01T00:00:00.000Z",
                    },
                ],
                credits=0,
            )
        if path == HIST:
            usd = {
                "price": 70000.5,
                "market_cap": 1.4e12,
                "percent_change_24h": 1.5,
                "percent_change_7d": -2.0,
                "percent_change_30d": 9.0,
                "volume_24h": 1,
            }
            quotes = [
                {"timestamp": self.day(i), "quote": {"USD": usd | {"timestamp": self.day(i)}}}
                for i in range(3)
            ]
            cid = params["id"]
            return ok({cid: {"id": int(cid), "symbol": "X", "quotes": quotes}}, credits=1)
        if path == GHIST:
            quotes = [
                {
                    "timestamp": self.day(i),
                    "btc_dominance": 52.1,
                    "eth_dominance": 17.0,
                    "quote": {"USD": {"total_market_cap": 2.6e12, "timestamp": self.day(i)}},
                }
                for i in range(2)
            ]
            return ok({"quotes": quotes}, credits=1)
        return 404, {"status": {"error_code": 404, "error_message": "no route"}}


def test_history_days_and_cost() -> None:
    assert h.history_days("2010-07-13T00:05:00.000Z") == 4631  # from 28 Apr 2013 to 1 Jan 2026
    assert h.history_days("2025-12-20T00:00:00.000Z") == 12
    assert h.history_days("2026-03-01T00:00:00.000Z") == 0
    assert h.history_days(None) == 4631
    assert (h.history_credits(4631), h.history_credits(12), h.history_credits(0)) == (47, 1, 0)


async def test_backfill_saves_coin_and_global_history_as_snapshots() -> None:
    conn = db.connect(":memory:")
    source = History()
    lines: list[str] = []
    report = await h.backfill_history(
        client(source), conn, top=3, max_credits=100, now=NOW, log=lines.append
    )
    assert report.errors == []
    hist = [p for path, p in source.calls if path == HIST]
    assert [p["id"] for p in hist] == ["1", "7"]  # NOW has no history before 2026
    assert hist[0] | {} == {
        "id": "1",
        "interval": "daily",
        "time_start": "2013-04-27T00:00:00Z",  # time_start is exclusive [probe]
        "time_end": "2026-01-01T00:00:00Z",
        "count": "10000",
    }
    assert (report.saved["coin"], report.saved["global"], report.credits) == (6, 2, 3)
    assert "estimate: 48 + 47 (global) = 95 credits" in lines[0]
    row = db.snapshots_on(conn, "coin", "1", datetime(2024, 3, 14).date())
    assert [r["taken_at"] for r in row] == ["2024-03-14T00:00:00Z"]
    data = row[0]["payload"]["data"]
    assert data == {
        "id": 1,
        "symbol": "BTC",
        "name": "Bitcoin",
        "usd": {
            "price": 70000.5,
            "market_cap": 1.4e12,
            "percent_change_24h": 1.5,
            "percent_change_7d": -2.0,
            "percent_change_30d": 9.0,
            "timestamp": "2024-03-14T00:00:00.000Z",
        },
    }
    assert row[0]["payload"]["evidence"]["endpoint"] == HIST
    g = db.snapshots_on(conn, "global", "", datetime(2024, 3, 13).date())[0]["payload"]["data"]
    assert g["btc_dominance"] == 52.1
    assert g["quote"]["USD"]["total_market_cap"] == 2.6e12
    # a second run finds everything done and spends nothing
    again = await h.backfill_history(
        client(source), conn, top=3, max_credits=100, now=NOW, log=lines.append
    )
    assert again.credits == 0
    assert "nothing left to backfill" in lines[-1]


async def test_backfill_refuses_above_the_credit_limit() -> None:
    source = History()
    lines: list[str] = []
    report = await h.backfill_history(
        client(source), db.connect(":memory:"), top=3, max_credits=10, now=NOW, log=lines.append
    )
    assert [p for p, _ in source.calls] == [MAP]
    assert report.errors == ["history: estimate 95 credits > --max-credits 10; nothing fetched"]


async def test_backfill_reports_failures() -> None:
    class Broken(History):
        def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
            if path == HIST and params["id"] == "1":
                return 500, {"status": {"error_code": 500, "error_message": "down"}}
            return super().respond(path, params)

    report = await h.backfill_history(
        client(Broken()),
        db.connect(":memory:"),
        top=3,
        max_credits=100,
        now=NOW,
        log=lambda _: None,
    )
    assert [e.split(":")[0] for e in report.errors] == ["history BTC"]
    assert report.saved["coin"] == 3  # the next coin still ran


async def test_backfilled_history_answers_a_claim_older_than_a_year() -> None:
    """End to end with the real fetch step: the date is beyond Basic's lookback."""
    from datetime import date

    from receipts.check.fetch import Fetcher
    from receipts.models import Claim

    conn = db.connect(":memory:")
    source = History()
    await h.backfill_history(
        client(source), conn, top=1, max_credits=100, now=NOW, log=lambda _: None
    )
    fetcher = Fetcher(client(source, "basic"), conn=conn)
    cl = Claim(span="x", type="price", subject="BTC", value=70000, unit="usd")
    obs = await fetcher.observe(cl, date(2024, 3, 14), date(2026, 12, 15))
    assert obs.unavailable is None
    assert [str(p.value) for p in obs.points] == ["70000.5"]
    assert obs.evidence[-1].served_from == "snapshot"


def test_cli_history(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    seen: dict[str, Any] = {}

    async def fake(cl: Any, conn: Any, **kw: Any) -> Any:
        seen.update(kw)
        return h.RunReport(taken_at="t")

    monkeypatch.setattr(h, "backfill_history", fake)
    assert h.main(["history", "--top", "20", "--max-credits", "500"]) == 0
    assert (seen["top"], seen["max_credits"]) == (20, 500)


def test_cli_history_prints_errors_and_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused estimate (--max-credits 0: a dry run) is printed, not swallowed."""
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))

    async def fake(cl: Any, conn: Any, **kw: Any) -> Any:
        return h.RunReport(taken_at="t", errors=["history: estimate 9 credits > --max-credits 0"])

    monkeypatch.setattr(h, "backfill_history", fake)
    assert h.main(["history", "--max-credits", "0"]) == 1
    assert "estimate 9 credits > --max-credits 0" in capsys.readouterr().out


# ------------------------------------------------------------------ T3.5 deploy: harvest service


async def test_ath_until_past_the_deadline_makes_no_call() -> None:
    source = Cmc(5)
    lines: list[str] = []
    reports = await h.ath_until(
        client(source),
        db.connect(":memory:"),
        top=5,
        until=NOW,
        every_min=60,
        now=lambda: NOW + timedelta(seconds=1),
        log=lines.append,
    )
    assert (reports, source.calls) == ([], [])
    assert "past" in lines[-1]


def test_cli_idle_after_keeps_the_process_alive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """In Docker (restart: unless-stopped) a finished sweep must not be restarted in a loop."""
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    events: list[str] = []

    async def sweeps(cl: Any, conn: Any, **kw: Any) -> list[Any]:
        events.append("sweeps")
        return []

    async def idle() -> None:
        events.append("idle")

    monkeypatch.setattr(h, "ath_until", sweeps)
    monkeypatch.setattr(h, "idle_forever", idle)
    assert h.main(["ath", "--idle-after"]) == 0
    assert events == ["sweeps", "idle"]
    events.clear()
    assert h.main(["ath"]) == 0
    assert events == ["sweeps"]


async def test_idle_forever_waits() -> None:
    import asyncio

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(h.idle_forever(), timeout=0.01)
