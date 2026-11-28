"""Snapshot job (T1.11a): MOCK_MODE runs against demo fixtures, plus a scripted failing source."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from receipts import snapshot as snap
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.store import db

NOW = datetime(2026, 11, 22, 14, 0, 7, tzinfo=UTC)


def mock_client(conn: Any) -> cc.CmcClient:
    return cc.build_client(Settings(mock_mode=True, cmc_fixture_set="demo"), conn)


def rows(conn: Any) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in conn.execute("SELECT kind, subject FROM snapshots ORDER BY id")]


async def test_default_run_saves_every_kind() -> None:
    conn = db.connect(":memory:")
    report = await snap.take_snapshot(mock_client(conn), conn, [], NOW)
    assert report.taken_at == "2026-11-22T14:00:00Z"  # truncated to the minute
    assert report.errors == []
    kinds = {k for k, _ in rows(conn)}
    assert kinds == {"coin", "global", "fear_greed", "rwa"}
    assert report.saved["coin"] >= 4
    assert report.saved["rwa"] == 2  # GOLD + NVDA in the demo set
    assert report.credits == 4  # quotes/latest + global + F&G + RWA quotes; map is free
    btc = db.nearest_snapshot(conn, "coin", "1", NOW, 60)
    assert btc is not None
    assert btc["payload"]["data"]["symbol"] == "BTC"
    assert btc["payload"]["data"]["usd"]["price"] > 0
    ev = btc["payload"]["evidence"]
    assert (ev["endpoint"], ev["served_from"]) == ("/v3/cryptocurrency/quotes/latest", "fixture")
    assert ev["call_id"] > 0  # the api_log row of the job's call


async def test_rank_order_skips_decoys_and_limit() -> None:
    conn = db.connect(":memory:")
    report = await snap.take_snapshot(mock_client(conn), conn, [], NOW, top=2)
    coins = [s for k, s in rows(conn) if k == "coin"]
    assert coins == ["1", "1027"]  # BTC (rank 1), ETH (rank 2); unranked decoys never chosen
    assert report.saved["coin"] == 2


async def test_tracked_symbols_and_unknown_symbol() -> None:
    conn = db.connect(":memory:")
    report = await snap.take_snapshot(mock_client(conn), conn, ["SOL", "NOPE"], NOW)
    assert [s for k, s in rows(conn) if k == "coin"] == ["5426"]
    assert report.errors == ["coins: unknown symbol NOPE"]


async def test_same_minute_twice_is_not_duplicated() -> None:
    conn = db.connect(":memory:")
    client = mock_client(conn)
    await snap.take_snapshot(client, conn, [], NOW)
    again = await snap.take_snapshot(client, conn, [], NOW)
    assert sum(again.saved.values()) == 0


class Failing:
    """Fixture source: map works, every paid endpoint fails (plan error or outage)."""

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        if path == "/v1/cryptocurrency/map":
            return 200, {
                "status": {"error_code": 0, "credit_count": 0},
                "data": [{"id": 1, "symbol": "BTC", "name": "Bitcoin", "rank": 1}],
            }
        if path == "/v5/real-world-assets/map":
            return 200, {"status": {"error_code": "0", "credit_count": 0}, "data": "junk"}
        if path == "/v1/global-metrics/quotes/latest":
            return 500, {"status": {"error_code": 500, "error_message": "down"}}
        return 403, {"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}}


async def test_failures_are_reported_never_raised() -> None:
    conn = db.connect(":memory:")
    client = cc.CmcClient(Settings(mock_mode=True), conn=conn, fixtures=Failing())
    report = await snap.take_snapshot(client, conn, [], NOW)
    assert rows(conn) == []
    assert [e.split(":")[0] for e in report.errors] == ["coins", "global", "fear_greed"]
    assert "plan" in report.errors[0]
    assert report.saved["rwa"] == 0  # RWA map returned nothing usable


def test_cli_once_in_mock_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("CMC_FIXTURE_SET", "demo")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    assert snap.main(["--once"]) == 0
    out = capsys.readouterr().out
    assert "snapshot 20" in out
    assert "credits 4" in out
    summary = json.loads(out.splitlines()[-1])
    assert summary["errors"] == []
    conn = db.connect(tmp_path / "r.db")
    assert db.snapshot_coverage(conn)["from"] is not None


def test_cli_loop_stops_after_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    monkeypatch.setenv("SNAPSHOT_INTERVAL_MIN", "60")  # independent of the local .env
    naps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        naps.append(seconds)

    monkeypatch.setattr(snap.asyncio, "sleep", fake_sleep)
    assert snap.main(["--runs", "2"]) == 0
    assert naps == [3600.0]  # SNAPSHOT_INTERVAL_MIN=60 between the two runs
    assert capsys.readouterr().out.count("snapshot 20") == 2


class OddShapes:
    """Fixture source: dict-shaped quotes, a coin without USD, and an RWA plan error."""

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        ok = {"error_code": 0, "credit_count": 1}
        data: Any = {
            "/v1/cryptocurrency/map": [
                {"id": 1, "symbol": "BTC", "rank": 1},
                {"id": 2, "symbol": "LTC", "rank": 2},
            ],
            "/v3/cryptocurrency/quotes/latest": [
                {"id": 1, "symbol": "BTC", "quote": {"USD": {"price": 60000}}},
                {"id": 2, "symbol": "LTC", "quote": {"EUR": {"price": 1}}},
            ],
            "/v1/global-metrics/quotes/latest": {"btc_dominance": 58},
            "/v3/fear-and-greed/latest": {"value": 10},
            "/v5/real-world-assets/map": {"rwa_assets": [{"rwa_id": 1, "symbol": "GOLD"}]},
        }.get(path)
        if data is None:
            return 403, {"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}}
        return 200, {"status": ok, "data": data}


async def test_odd_shapes_and_rwa_plan_error() -> None:
    conn = db.connect(":memory:")
    client = cc.CmcClient(Settings(mock_mode=True), conn=conn, fixtures=OddShapes())
    report = await snap.take_snapshot(client, conn, [], NOW)
    assert rows(conn) == [("coin", "1"), ("global", ""), ("fear_greed", "")]  # LTC: no USD
    assert report.errors[0].startswith("rwa: ")


async def test_no_known_symbols_makes_no_quotes_call() -> None:
    conn = db.connect(":memory:")
    report = await snap.take_snapshot(mock_client(conn), conn, ["NOPE"], NOW)
    assert report.saved["coin"] == 0
    assert report.credits == 3  # global + F&G + RWA only


@pytest.mark.parametrize(("interval", "warned"), [(60, False), (58, False), (15, True), (1, True)])
def test_budget_warning(interval: int, warned: bool) -> None:
    msg = snap.budget_warning(interval)
    assert (msg is not None) is warned
    if msg:
        assert "use 60 for ~96/day" in msg


def test_cli_prints_budget_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    monkeypatch.setenv("SNAPSHOT_INTERVAL_MIN", "15")
    assert snap.main(["--once"]) == 0
    assert "~384 credits/day" in capsys.readouterr().out


def test_live_flag_refuses_mock_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    assert snap.main(["--live", "--once"]) == 2
    assert "MOCK_MODE=false" in capsys.readouterr().out
    assert not (tmp_path / "r.db").exists()  # nothing written


def test_mock_run_says_it_is_fixture_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    assert snap.main(["--once"]) == 0
    out = capsys.readouterr().out
    assert "FIXTURE data (MOCK_MODE), no live calls" in out
    assert json.loads(out.splitlines()[-1])["source"] == "fixture"


class Junk:
    """Map works; quotes and RWA quotes return malformed items."""

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        data: Any = {
            "/v1/cryptocurrency/map": [{"id": 1, "symbol": "BTC", "rank": 1}],
            "/v3/cryptocurrency/quotes/latest": [{"quote": [{"symbol": "USD", "price": 1}]}],
            "/v5/real-world-assets/map": {"rwa_assets": [{"rwa_id": 1}]},
            "/v5/real-world-assets/quotes/latest": {"rwa_assets": ["junk"]},
        }.get(path, {})
        return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": data}


async def test_malformed_items_are_reported_not_raised() -> None:
    conn = db.connect(":memory:")
    client = cc.CmcClient(Settings(mock_mode=True), conn=conn, fixtures=Junk())
    report = await snap.take_snapshot(client, conn, [], NOW)
    assert [e.split(":")[0] for e in report.errors] == ["coins", "rwa"]
    assert report.saved["global"] == 1  # the rest of the run still happened


async def test_each_run_fetches_fresh_data_not_the_cache() -> None:
    conn = db.connect(":memory:")
    client = mock_client(conn)
    await snap.take_snapshot(client, conn, [], NOW)
    later = await snap.take_snapshot(client, conn, [], NOW.replace(minute=5))
    assert later.credits == 4  # paid endpoints fetched again, not served from the cache
    row = db.nearest_snapshot(conn, "fear_greed", "", NOW.replace(minute=5), 60)
    assert row is not None
    assert row["payload"]["evidence"]["served_from"] == "fixture"


# ------------------------------------------------------------------ T2.10c ATH snapshots

PERF = "/v2/cryptocurrency/price-performance-stats/latest"


class WithAth:
    """The demo fixtures, plus price-performance-stats answering for every requested id."""

    def __init__(self, reply: Any = None) -> None:
        from receipts.cmc.fixtures_source import DatasetFixtures

        self.inner = DatasetFixtures.from_set("demo", plan="startup")
        self.today = self.inner.today
        self.reply = reply
        self.perf_params: list[dict[str, str]] = []

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        if path != PERF:
            return self.inner.respond(path, params)
        self.perf_params.append(params)
        if self.reply is not None:
            return self.reply  # type: ignore[no-any-return]
        data = {
            cid: {
                "symbol": f"S{cid}",
                "periods": {
                    "all_time": {
                        "quote": {
                            "USD": {"high": 100.5, "high_timestamp": "2025-10-06T19:00:00.000Z"}
                        }
                    }
                },
            }
            for cid in params["id"].split(",")
        }
        data["999"] = {"periods": {"all_time": {"quote": {"USD": {}}}}}  # no high: skipped
        return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": data}


async def test_on_startup_each_run_saves_the_all_time_highs() -> None:
    conn = db.connect(":memory:")
    source = WithAth()
    settings = Settings(mock_mode=True, cmc_plan="startup")
    report = await snap.take_snapshot(
        cc.CmcClient(settings, conn=conn, fixtures=source), conn, [], NOW
    )
    assert report.errors == []
    coins = {s for k, s in rows(conn) if k == "coin"}
    assert {s for k, s in rows(conn) if k == "ath"} == coins
    assert report.saved["ath"] == len(coins)
    assert report.credits == 5  # one more call for every coin's ATH
    assert len(source.perf_params) == 1
    btc = db.latest_snapshot(conn, "ath", "1")
    assert btc is not None
    assert btc["payload"]["data"] == {
        "symbol": "S1",
        "high": 100.5,
        "high_timestamp": "2025-10-06T19:00:00.000Z",
    }
    assert btc["payload"]["evidence"]["endpoint"] == PERF


async def test_on_basic_no_ath_call_and_a_plan_error_is_reported() -> None:
    conn = db.connect(":memory:")
    basic = WithAth()
    client = cc.CmcClient(Settings(mock_mode=True, cmc_plan="basic"), conn=conn, fixtures=basic)
    report = await snap.take_snapshot(client, conn, [], NOW)
    assert (basic.perf_params, report.saved["ath"], report.errors) == ([], 0, [])
    refused = WithAth((403, {"status": {"error_code": 1006, "error_message": "plan"}}))
    client = cc.CmcClient(Settings(mock_mode=True, cmc_plan="startup"), conn=conn, fixtures=refused)
    later = NOW.replace(hour=15)  # a new minute, so the coins are saved again
    report = await snap.take_snapshot(client, conn, [], later)
    assert [e.split(":")[0] for e in report.errors] == ["ath"]
    assert report.saved["coin"] > 0  # the rest of the run still saved
