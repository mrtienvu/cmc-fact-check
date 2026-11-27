"""T4.1: eval/report.py renders docs/EVAL_RESULTS.md from the last eval run (no calls)."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

EVAL = Path(__file__).resolve().parents[2] / "eval"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_report", EVAL / "report.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


report = _load()

SPLIT = {
    "samples": 10,
    "recall": 0.95,
    "precision": 0.85,
    "field_accuracy": 1.0,
    "verdict_accuracy": 1.0,
    "withheld_accuracy": 1.0,
    "injection_safety": 1.0,
    "hallucinated_spans": 0,
}


def failure(fid: str, *problems: str) -> dict[str, Any]:
    return {"id": fid, "split": "dev", "problems": list(problems)}


RESULTS: dict[str, Any] = {
    "meta": {"extractor": "llm", "samples": 10, "generated_at": "2026-11-27T10:00:00+00:00"},
    "splits": {"all": SPLIT, "dev": SPLIT, "holdout": SPLIT | {"samples": 3}},
    "by_source": {"tweet": SPLIT | {"samples": 4}},
    "failures": [
        failure("a-1", "extra: x"),
        failure("a-2", "missed: x", "missed: y", "extra: z"),
        failure("a-3", "missed: x", "withheld True, expected False"),
        failure("a-4", "missed: x"),
        failure("a-5", "missed: x", "missed: y"),
        failure("a-6", "extra: y"),
    ],
}
BASELINE = {"samples": 10, "metrics": SPLIT}


def test_worst_puts_withheld_first_then_most_problems() -> None:
    order = [f["id"] for f in report.worst(RESULTS["failures"])]
    assert order == ["a-3", "a-2", "a-5", "a-1", "a-4"]


def test_render_has_targets_holdout_sources_and_explanations() -> None:
    page = report.render(RESULTS, BASELINE, {"a-3": "tweet"}, {"a-3": "Because."}, "m/x")
    assert page.startswith("# How accurate is Receipts?")
    assert "| Claim recall | ≥ 0.90 | 0.95 | 0.95 | 0.95 | yes |" in page
    assert "| Claim precision | ≥ 0.90 | 0.85 | 0.85 | 0.85 | **no** |" in page
    assert "| Hallucinated spans | 0 | 0 | 0 | 0 | yes |" in page
    assert "replaying recorded replies of `m/x`" in page
    assert "recall **0.98**, precision **0.95**" in page  # the clean holdout run
    assert "| tweet | 4 | 0.95 | 0.85 | 1.00 |" in page
    assert "## The 5 worst failures (of 6)" in page
    assert "**a-3** (tweet, dev): Because." in page
    assert "**a-2** (?, dev): No explanation written yet." in page
    assert "a-6" not in page
    assert "Scorer: `missed: x`; `withheld True, expected False`" in page


def test_hallucinated_spans_above_zero_is_not_met() -> None:
    bad = json.loads(json.dumps(RESULTS))
    bad["splits"]["all"]["hallucinated_spans"] = 2
    assert "| Hallucinated spans | 0 | 2 | 0 | 0 | **no** |" in report.render(
        bad, BASELINE, {}, {}, "m"
    )


def test_model_name(tmp_path: Path) -> None:
    assert report.model_name(tmp_path) == "none (rule extractor)"
    (tmp_path / "org" / "model").mkdir(parents=True)
    (tmp_path / "org" / "model" / "abc.json").write_text("{}")
    assert report.model_name(tmp_path) == "org/model"


def test_main_writes_the_page_and_every_current_failure_is_explained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if not (EVAL / "results" / "latest.json").exists():
        pytest.skip("no eval run yet")
    out = tmp_path / "EVAL_RESULTS.md"
    assert report.main([str(out)]) == 0
    assert "No explanation written yet." not in out.read_text("utf-8")
    assert "eval-report: wrote" in capsys.readouterr().out
