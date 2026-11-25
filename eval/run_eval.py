"""Offline eval runner (`make eval`, EVAL_PLAN §3).

Runs every sample in eval/dataset.jsonl through the real pipeline in MOCK_MODE (frozen CMC
fixtures; the rule extractor until recorded LLM outputs exist, T2.1), scores it with
scoring.py, writes eval/results/latest.{json,md} and fails if a metric drops below
eval/baseline.json. `--write-baseline` writes the baseline: only with Tien's OK.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from receipts.check.pipeline import Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from scoring import METRICS, Extracted, Outcome, compare, markdown, score

EVAL = Path(__file__).resolve().parent
EXTRACTOR = "rules"


def load(path: Path) -> list[dict[str, Any]]:
    """The dataset, one JSON object per line."""
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


async def run(samples: list[dict[str, Any]]) -> list[Outcome]:
    """One pipeline per fixture set; every sample checked at its written_at."""
    pipelines: dict[str, Pipeline] = {}
    outcomes = []
    for sample in samples:
        fixture = sample.get("fixture", "demo")
        if fixture not in pipelines:
            settings = Settings(
                mock_mode=True, cmc_fixture_set=fixture, cmc_plan="basic", tolerance_overrides={}
            )
            pipelines[fixture] = Pipeline(settings, build_client(settings))
        receipt = await pipelines[fixture].check(
            sample["text"], date.fromisoformat(sample["written_at"])
        )
        outcomes.append(
            Outcome(
                extracted=[
                    Extracted(
                        r.claim.span,
                        r.claim.type,
                        r.claim.subject,
                        r.claim.value,
                        r.claim.unit,
                        r.claim.window,
                        r.verdict,
                    )
                    for r in receipt.results
                ],
                withheld=receipt.withheld,
                quarantined=[q.text for q in receipt.guard.quarantined],
                cleaned_text=receipt.cleaned_text,
            )
        )
    return outcomes


def gated(metrics: dict[str, Any]) -> dict[str, Any]:
    """The metrics the baseline gate covers."""
    return {key: metrics[key] for key, _ in METRICS}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="frozen fixtures (the default)")
    parser.add_argument("--dataset", type=Path, default=EVAL / "dataset.jsonl")
    parser.add_argument("--out", type=Path, default=EVAL / "results")
    parser.add_argument("--baseline", type=Path, default=EVAL / "baseline.json")
    parser.add_argument("--write-baseline", action="store_true", help="only with Tien's OK")
    args = parser.parse_args(argv)

    samples = load(args.dataset)
    report = score(samples, asyncio.run(run(samples)))
    summary = markdown(report, extractor=EXTRACTOR)
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {
        "extractor": EXTRACTOR,
        "samples": len(samples),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (args.out / "latest.json").write_text(
        json.dumps({"meta": meta} | report, indent=2) + "\n", "utf-8"
    )
    (args.out / "latest.md").write_text(summary, "utf-8")
    print(summary)

    current = gated(report["splits"]["all"])
    if args.write_baseline:
        baseline = {"extractor": EXTRACTOR, "samples": len(samples), "metrics": current}
        args.baseline.write_text(json.dumps(baseline, indent=2) + "\n", "utf-8")
        print(f"eval: baseline written to {args.baseline}")
        return 0
    if not args.baseline.exists():
        print("eval: no baseline yet (written after Tien approves): not gating")
        return 0
    drops = compare(current, json.loads(args.baseline.read_text("utf-8"))["metrics"])
    if drops:
        print("eval: BELOW BASELINE\n  " + "\n  ".join(drops))
        return 1
    print("eval: OK (no metric below baseline)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
