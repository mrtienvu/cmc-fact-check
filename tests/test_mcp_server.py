"""T2.6a: the MCP tool check_claims (SPEC §8), via an in-memory MCP client. No live calls."""

import json
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from receipts import mcp_server as m
from receipts.config import Settings
from receipts.store import db


def settings(tmp_path: Path, **kw: Any) -> Settings:
    base: dict[str, Any] = {
        "mock_mode": True,
        "cmc_fixture_set": "demo",
        "db_path": tmp_path / "r.db",
        "llm_recorded_dir": tmp_path / "rec",
        "base_url": "https://receipts.test",
    }
    return Settings(**(base | kw))


def payload(result: Any) -> dict[str, Any]:
    assert not result.is_error, result.content
    data: dict[str, Any] = json.loads(result.content[0].text)
    return data


async def test_tool_is_listed_with_the_spec_description(tmp_path: Path) -> None:
    async with Client(m.build_server(m.Checker(settings(tmp_path)))) as client:
        tools = (await client.list_tools()).tools
    (tool,) = tools
    assert tool.name == "check_claims"
    assert tool.description == m.DESCRIPTION
    assert DESCRIPTION_TEXT in (tool.description or "")
    assert set(tool.input_schema["properties"]) == {"text", "written_at"}
    assert tool.input_schema["required"] == ["text"]


DESCRIPTION_TEXT = (
    "Fact-check number-based crypto claims against CoinMarketCap data. Use it before repeating "
    "a crypto number, or to check another source."
)


async def test_check_claims_returns_the_contract_and_stores_the_receipt(tmp_path: Path) -> None:
    checker = m.Checker(settings(tmp_path))
    async with Client(m.build_server(checker)) as client:
        result = await client.call_tool("check_claims", {"text": "BTC at 97K and ETH at 3.4K."})
    out = payload(result)
    assert set(out) == {"receipt_id", "headline", "summary", "results", "url"}
    assert out["headline"] == "Holds up: 2 of 2 claims check out."
    assert out["url"] == f"https://receipts.test/r/{out['receipt_id']}"
    assert out["summary"]["correct"] == 2
    first = out["results"][0]
    assert set(first) == {"span", "verdict", "claimed", "actual", "diff", "rule"}
    assert (first["span"], first["verdict"]) == ("BTC at 97K", "correct")
    assert first["actual"].startswith("$")
    await checker.aclose()
    stored = db.get_receipt(db.connect(tmp_path / "r.db"), out["receipt_id"])
    assert stored is not None


async def test_written_at_is_used(tmp_path: Path) -> None:
    checker = m.Checker(settings(tmp_path))
    args = {"text": "ETH just hit $3,250.", "written_at": "2026-11-01"}
    async with Client(m.build_server(checker)) as client:
        out = payload(await client.call_tool("check_claims", args))
    assert [r["verdict"] for r in out["results"]] == ["outdated"]
    await checker.aclose()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            {"text": "BTC at 97K", "written_at": "1 Nov"},
            "written_at must be a date like 2026-11-01",
        ),
        ({"text": "  "}, "text is empty"),
        ({"text": "x" * 4001}, "longer than 4000 characters"),
    ],
)
async def test_bad_input_is_a_tool_error(
    tmp_path: Path, args: dict[str, Any], message: str
) -> None:
    checker = m.Checker(settings(tmp_path))
    async with Client(m.build_server(checker)) as client:
        result = await client.call_tool("check_claims", args)
    assert result.is_error
    assert message in result.content[0].text
    await checker.aclose()


async def test_checker_reuses_one_pipeline_and_closes_cleanly(tmp_path: Path) -> None:
    checker = m.Checker(settings(tmp_path))
    await checker.aclose()  # nothing opened yet: a no-op
    first = checker.pipeline()
    assert checker.pipeline() is first
    await checker.aclose()
    assert checker.pipeline() is not first  # reopened after close


def test_main_runs_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(
        m.MCPServer, "run", lambda self, transport="stdio", **kw: seen.append(transport)
    )
    assert m.main([]) == 0
    assert seen == ["stdio"]


async def test_daily_budget_reached_is_a_tool_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from receipts.check import pipeline as p

    checker = m.Checker(settings(tmp_path))

    async def over(*args: Any, **kwargs: Any) -> Any:
        raise p.DailyBudgetReached(450)

    monkeypatch.setattr(checker.pipeline(), "check", over)
    async with Client(m.build_server(checker)) as client:
        result = await client.call_tool("check_claims", {"text": "BTC at 97K"})
    assert result.is_error
    assert "credit budget" in result.content[0].text
    await checker.aclose()


def test_caller_key_outside_a_request_is_none() -> None:
    from mcp.server.mcpserver import Context

    assert m.caller_key(Context()) is None


async def test_rate_limit_applies_only_to_http_callers(tmp_path: Path) -> None:
    calls: list[str] = []

    def deny(ip: str) -> bool:
        calls.append(ip)
        return False

    server = m.build_server(m.Checker(settings(tmp_path)), allow=deny)
    async with Client(server) as client:  # in-memory: no HTTP request, so no IP to limit
        result = await client.call_tool("check_claims", {"text": "BTC at 97K."})
    assert not result.is_error
    assert calls == []
