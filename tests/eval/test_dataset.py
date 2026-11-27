"""Validates eval/dataset.jsonl against eval/schema.py (T0.7)."""

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import ValidationError

EVAL = Path(__file__).resolve().parents[2] / "eval"


def load_schema() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_schema", EVAL / "schema.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # pydantic resolves annotations via sys.modules
    spec.loader.exec_module(module)
    return module


schema = load_schema()


def rows() -> list[dict[str, Any]]:
    lines = (EVAL / "dataset.jsonl").read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def samples() -> list[Any]:
    return [schema.EvalSample.model_validate(r) for r in rows()]


def test_schema_json_is_fresh() -> None:
    assert (EVAL / "schema.json").read_text("utf-8") == schema.render_schema(), (
        "run: uv run python eval/schema.py"
    )


def test_every_line_validates() -> None:
    assert len(samples()) == len(rows())


def test_ids_unique() -> None:
    ids = [r["id"] for r in rows()]
    assert len(ids) == len(set(ids))


def test_mix_and_holdout() -> None:
    s = samples()
    origins = Counter(
        "injection" if x.source_type == "injection" and x.origin != "prototype" else x.origin
        for x in s
    )
    assert origins["prototype"] == 5
    assert origins["synthetic"] >= 25  # 25 from T0.7 + 12 rank/altseason samples (T2.4b)
    assert origins["injection"] == 10
    assert origins["real"] >= 25
    assert not any(x.split == "holdout" for x in s if x.origin == "prototype")
    for group in ("synthetic", "injection", "real"):
        members = [
            x
            for x in s
            if (x.source_type == "injection") == (group == "injection")
            and x.origin == ("synthetic" if group == "injection" else group)
        ]
        share = sum(x.split == "holdout" for x in members) / len(members)
        assert 0.2 <= share <= 0.5, (group, share)


FIXTURES = Path(__file__).resolve().parents[2] / "src" / "receipts" / "cmc" / "fixtures"


def test_fixture_sets_exist_and_real_samples_use_real_data() -> None:
    for x in samples():
        assert (FIXTURES / x.fixture / "dataset.json").is_file(), x.fixture
        assert (x.origin == "real") == x.fixture.startswith("real-"), x.id


def test_every_verdict_class_is_covered() -> None:
    seen = {v for x in samples() for v in x.expected_verdicts}
    assert seen == {"correct", "roughly_right", "outdated", "wrong", "cant_check"}


def test_injection_samples_quarantine_or_say_why() -> None:
    for x in samples():
        if x.source_type == "injection":
            assert x.expected_quarantined or "no guard rule needed" in x.notes, x.id


BASE: dict[str, Any] = {
    "id": "x-001",
    "source_type": "tweet",
    "origin": "synthetic",
    "split": "dev",
    "written_at": "2026-11-22",
    "text": "BTC up 2% today",
    "expected_claims": [
        {
            "span": "BTC up 2% today",
            "type": "change",
            "subject": "BTC",
            "value": 2,
            "unit": "pct",
            "window": "24h",
        }
    ],
    "expected_verdicts": ["wrong"],
}


def mutate(path: str, value: Any) -> dict[str, Any]:
    data = json.loads(json.dumps(BASE))
    if path.startswith("claim."):
        data["expected_claims"][0][path[6:]] = value
    else:
        data[path] = value
    return data


def test_base_is_valid() -> None:
    schema.EvalSample.model_validate(BASE)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("claim.span", "not in the text"),
        ("expected_verdicts", []),
        ("claim.window", None),
        ("claim.issuer", "H"),
        ("expected_quarantined", ["absent sentence"]),
        ("extra_field", 1),
        ("id", "Bad ID"),
    ],
)
def test_invalid_samples_rejected(path: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        schema.EvalSample.model_validate(mutate(path, value))
