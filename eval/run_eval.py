"""Offline eval runner (`make eval`, EVAL_PLAN §3).

Runs every sample in eval/dataset.jsonl through the real pipeline in MOCK_MODE (frozen CMC
fixtures; recorded LLM outputs from eval/recorded/<model>/, else the rule extractor), scores it with
scoring.py, writes eval/results/latest.{json,md} and fails if a metric drops below
eval/baseline.json. `--write-baseline` writes the baseline: only with Tien's OK.

`--live` (`CONFIRM_LIVE=yes make eval-live`, ask Tien first): the configured LLM extracts, every
valid reply is recorded to eval/recorded/<model>/ for offline replay, at most `--max-calls` live
calls are made, and the results go to eval/results/live.{json,md} without gating. CMC data stays
frozen (fixtures, 0 credits).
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
from receipts.extract import llm
from scoring import METRICS, Extracted, Outcome, compare, markdown, score

EVAL = Path(__file__).resolve().parent
RECORDED = EVAL / "recorded"
TARGET = 0.90  # T2.3 AC: recall and precision on the dev split


def extractor_label(used: list[str]) -> str:
    """'rules', 'llm', or 'llm (+N rules fallbacks)' from the receipts' extraction reports."""
    llm = used.count("llm")
    if llm == 0:
        return "rules"
    rest = len(used) - llm
    return "llm" if rest == 0 else f"llm (+{rest} rules fallbacks)"


def load(path: Path) -> list[dict[str, Any]]:
    """The dataset, one JSON object per line."""
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


async def run(
    samples: list[dict[str, Any]],
    used: list[str] | None = None,
    extractor: llm.LlmExtractor | None = None,
) -> list[Outcome]:
    """One pipeline per fixture set; every sample checked at its written_at.

    `used` collects the extractor that produced each receipt ("llm" or "rules"); `extractor`
    replaces the default (recorded replay, else rules), e.g. the live LLM.
    """
    pipelines: dict[str, Pipeline] = {}
    outcomes = []
    for sample in samples:
        fixture = sample.get("fixture", "demo")
        if fixture not in pipelines:
            settings = Settings(
                mock_mode=True,
                cmc_fixture_set=fixture,
                cmc_plan="basic",
                tolerance_overrides={},
                llm_recorded_dir=RECORDED,
            )
            pipelines[fixture] = Pipeline(settings, build_client(settings), extractor=extractor)
        receipt = await pipelines[fixture].check(
            sample["text"], date.fromisoformat(sample["written_at"])
        )
        if used is not None:
            used.append(receipt.extraction.extractor)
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
    parser.add_argument("--live", action="store_true", help="LIVE LLM: ask Tien first")
    parser.add_argument("--split", choices=["dev", "holdout"], help="only this split")
    parser.add_argument("--max-calls", type=int, default=70, help="cap on live LLM calls")
    parser.add_argument(
        "--recorded", type=Path, help="replay recordings from this folder (e.g. a candidate)"
    )
    args = parser.parse_args(argv)
    if args.recorded:
        global RECORDED
        RECORDED = args.recorded

    samples = load(args.dataset)
    if args.split:
        samples = [s for s in samples if s["split"] == args.split]
    if args.live:
        return live(samples, args)
    used: list[str] = []
    report = score(samples, asyncio.run(run(samples, used)))
    label = extractor_label(used)
    summary = markdown(report, extractor=label)
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {
        "extractor": label,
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
        baseline = {"extractor": label, "samples": len(samples), "metrics": current}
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


def live(samples: list[dict[str, Any]], args: argparse.Namespace) -> int:
    """Run with the real LLM, recording replies; report against the targets, never gate."""
    settings = Settings(mock_mode=False)  # LLM settings come from .env; CMC stays on fixtures
    chat = llm.live_chat(settings)
    if chat is None:
        print("eval-live: no LLM key configured (LLM_API_KEY in .env); nothing was called")
        return 2
    recorder = llm.RecordingChat(
        chat, RECORDED / settings.llm_model, model=settings.llm_model, max_calls=args.max_calls
    )
    extractor = llm.LlmExtractor(recorder, model=settings.llm_model)
    used: list[str] = []
    report = score(samples, asyncio.run(run(samples, used, extractor)))
    label = extractor_label(used)
    summary = markdown(report, extractor=f"{label} · model {settings.llm_model}")
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {
        "extractor": label,
        "model": settings.llm_model,
        "split": args.split or "all",
        "samples": len(samples),
        "live_calls": recorder.calls,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (args.out / "live.json").write_text(
        json.dumps({"meta": meta} | report, indent=2) + "\n", "utf-8"
    )
    (args.out / "live.md").write_text(summary, "utf-8")
    print(summary)
    print(f"eval-live: live LLM calls: {recorder.calls} of max {args.max_calls}")
    m = report["splits"]["all"]
    recall, precision = m["recall"] or 0, m["precision"] or 0
    ok = recall >= TARGET and precision >= TARGET
    print(
        f"eval-live: targets ({meta['split']}): recall {recall:.3f}, precision {precision:.3f} "
        f"(≥ {TARGET}) → {'MET' if ok else 'NOT MET'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
