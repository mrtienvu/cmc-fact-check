"""T3.2: GET /api/rules, built from the live tolerance table (overrides included)."""

from pathlib import Path
from typing import Any, get_args

from fastapi.testclient import TestClient

from receipts.api import app as api
from receipts.api import rules
from receipts.check.tolerances import DEFAULTS, load_tolerances
from receipts.config import Settings
from receipts.models import ClaimType


def get_rules(tmp_path: Path, **kw: Any) -> list[dict[str, Any]]:
    settings = Settings(
        mock_mode=True, db_path=tmp_path / "r.db", llm_recorded_dir=tmp_path / "rec", **kw
    )
    with TestClient(api.create_app(settings)) as c:
        resp = c.get("/api/rules")
    assert resp.status_code == 200
    body: list[dict[str, Any]] = resp.json()
    return body


def test_every_claim_type_is_listed_once(tmp_path: Path) -> None:
    body = get_rules(tmp_path)
    assert sorted(r["type"] for r in body) == sorted(get_args(ClaimType))
    keys = {"type", "label", "example", "endpoint", "correct", "roughly_right", "rule", "checked"}
    assert all(set(r) == keys for r in body)


def test_bands_and_rules_match_the_checkers(tmp_path: Path) -> None:
    by_type = {r["type"]: r for r in get_rules(tmp_path)}
    price = by_type["price"]
    assert (price["correct"], price["roughly_right"]) == ("±0.5% (±1.5% if approximate)", "±3%")
    assert price["checked"] is True
    assert (by_type["change"]["correct"], by_type["change"]["roughly_right"]) == ("±1 pt", "±3 pts")
    assert (by_type["rank"]["correct"], by_type["rank"]["roughly_right"]) == ("exact", "±1 place")
    assert by_type["rwa_premium"]["correct"] == "±25 bps"
    assert by_type["fear_greed"]["rule"].startswith("Index within ±3 points")
    for t in ("forecast", "other"):
        assert by_type[t]["checked"] is False
        assert by_type[t]["correct"] is None
    ath = by_type["ath"]  # T2.10b: checked on Startup, "Can't check" on Basic
    assert (ath["checked"], ath["correct"], ath["roughly_right"]) == (True, "±0.5%", "±3%")
    assert "Startup" in ath["rule"]


def test_overrides_from_settings_are_shown(tmp_path: Path) -> None:
    body = get_rules(tmp_path, tolerance_overrides={"price": {"correct": "1", "rough": "5"}})
    price = next(r for r in body if r["type"] == "price")
    assert price["roughly_right"] == "±5%"
    assert price["rule"].startswith("Price within ±1% is correct")


def test_band_formatting() -> None:
    assert rules.band(DEFAULTS["btc_dominance"].correct, "pts") == "±0.5 pts"
    assert rules.band(DEFAULTS["rank"].rough, "rank") == "±1 place"
    assert rules.band(DEFAULTS["rank"].rough * 2, "rank") == "±2 places"
    tols = load_tolerances({"rank": {"correct": "1", "rough": "2"}})
    assert rules.rules_table(tols)[6]["correct"] == "±1 place"
