"""eval/run_eval.py end to end on a 2-sample dataset (offline: demo fixtures, rule extractor)."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

EVAL = Path(__file__).resolve().parents[2] / "eval"


def _load() -> ModuleType:
    sys.path.insert(0, str(EVAL))  # run_eval imports its sibling scoring.py
    spec = importlib.util.spec_from_file_location("eval_run", EVAL / "run_eval.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_run"] = module
    spec.loader.exec_module(module)
    return module


run_eval = _load()
SAMPLES = [
    line
    for line in (EVAL / "dataset.jsonl").read_text("utf-8").splitlines()
    if '"id": "p-ai"' in line or '"id": "p-inj"' in line
]


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text("\n".join(SAMPLES) + "\n", "utf-8")
    return {"dataset": dataset, "out": tmp_path / "results", "baseline": tmp_path / "base.json"}


def argv(p: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--offline",
        "--dataset",
        str(p["dataset"]),
        "--out",
        str(p["out"]),
        "--baseline",
        str(p["baseline"]),
        *extra,
    ]


def test_runs_scores_and_gates(
    paths: dict[str, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_eval, "RECORDED", paths["out"] / "no-recordings")  # rules only
    assert len(SAMPLES) == 2
    assert run_eval.main(argv(paths)) == 0  # no baseline: not gating
    assert "no baseline yet" in capsys.readouterr().out
    latest = json.loads((paths["out"] / "latest.json").read_text("utf-8"))
    assert latest["meta"]["extractor"] == "rules"
    m = latest["splits"]["all"]
    assert (m["recall"], m["precision"], m["verdict_accuracy"], m["injection_safety"]) == (
        1.0,
        1.0,
        1.0,
        1.0,
    )
    assert (paths["out"] / "latest.md").read_text("utf-8").startswith("# Eval results")

    assert run_eval.main(argv(paths, "--write-baseline")) == 0
    baseline = json.loads(paths["baseline"].read_text("utf-8"))
    assert baseline["metrics"]["recall"] == 1.0
    assert run_eval.main(argv(paths)) == 0
    assert "eval: OK" in capsys.readouterr().out

    baseline["metrics"]["hallucinated_spans"] = -1  # impossible to meet: forces a failure
    paths["baseline"].write_text(json.dumps(baseline), "utf-8")
    assert run_eval.main(argv(paths)) == 1
    assert "BELOW BASELINE" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("used", "label"),
    [
        (["rules", "rules"], "rules"),
        (["llm", "llm"], "llm"),
        (["llm", "rules", "llm", "rules"], "llm (+2 rules fallbacks)"),
    ],
)
def test_extractor_label(used: list[str], label: str) -> None:
    assert run_eval.extractor_label(used) == label


def test_live_run_records_scores_dev_and_does_not_gate(
    paths: dict[str, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from receipts.extract import llm

    class Fake:
        async def complete(self, messages: Any, schema: Any) -> str:
            return '{"claims": []}'  # an extractor that finds nothing

    monkeypatch.setattr(llm, "live_chat", lambda settings: Fake())
    monkeypatch.setattr(run_eval, "RECORDED", paths["out"] / "recorded")
    code = run_eval.main([*argv(paths), "--live", "--split", "dev", "--max-calls", "1"])
    out = capsys.readouterr().out
    assert code == 0  # live runs report; they never gate against the offline baseline
    assert "live LLM calls: 1 of max 1" in out
    assert "targets (dev): recall" in out
    live = json.loads((paths["out"] / "live.json").read_text("utf-8"))
    assert live["meta"]["split"] == "dev"
    assert not (paths["out"] / "latest.json").exists()
    assert len(list((paths["out"] / "recorded").rglob("*.json"))) == 1


def test_live_run_without_a_key_stops(
    paths: dict[str, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from receipts.extract import llm

    monkeypatch.setattr(llm, "live_chat", lambda settings: None)
    assert run_eval.main([*argv(paths), "--live"]) == 2
    assert "no LLM key" in capsys.readouterr().out


def test_recorded_folder_option(paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    folder = paths["out"] / "candidate"
    monkeypatch.setattr(run_eval, "RECORDED", run_eval.RECORDED)  # restored after the test
    assert run_eval.main([*argv(paths), "--recorded", str(folder)]) == 0
    assert folder == run_eval.RECORDED
