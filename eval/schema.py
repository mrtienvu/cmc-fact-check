"""Eval dataset schema (EVAL_PLAN §2). `python eval/schema.py` regenerates eval/schema.json."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_PATH = Path(__file__).with_name("schema.json")

ClaimType = Literal[
    "price",
    "change",
    "mcap",
    "total_mcap",
    "btc_dominance",
    "fear_greed",
    "rank",
    "ath",
    "altseason",
    "rwa_avg_price",
    "rwa_premium",
    "forecast",
    "other",
]
Verdict = Literal["correct", "roughly_right", "outdated", "wrong", "cant_check"]


class ExpectedClaim(BaseModel):
    """A claim the extractor should find (mirrors SPEC §3 Claim, without evidence)."""

    model_config = ConfigDict(extra="forbid")

    span: str = Field(min_length=1)
    type: ClaimType
    subject: str | None = None
    issuer: str | None = None
    value: float
    unit: Literal["usd", "pct", "pts", "bps", "rank", "index"]
    window: Literal["24h", "7d", "30d"] | None = None
    approx: bool = False
    as_of: date | None = None
    index_source: str | None = None  # fear_greed only: provider named in the text


class EvalSample(BaseModel):
    """One labelled sample. Verdicts are against the frozen fixture set named in `fixture`."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z]+-[a-z0-9]+$")
    source_type: Literal["tweet", "ai_answer", "article", "telegram", "injection"]
    origin: Literal["real", "synthetic", "prototype"]
    split: Literal["dev", "holdout"]
    fixture: str = Field(default="demo", pattern=r"^(demo|real-\d{4}-\d{2}-\d{2})$")
    written_at: date
    text: str = Field(min_length=1)
    expected_claims: list[ExpectedClaim]
    expected_verdicts: list[Verdict]
    expected_quarantined: list[str] = []
    expected_withheld: bool = False
    notes: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> EvalSample:
        if len(self.expected_verdicts) != len(self.expected_claims):
            raise ValueError("one expected verdict per expected claim")
        for c in self.expected_claims:
            if c.span not in self.text:
                raise ValueError(f"span not in text: {c.span!r}")
            if (c.type == "change") != (c.window is not None):
                raise ValueError(f"window must be set exactly for change claims: {c.span!r}")
            if (c.type == "rwa_premium") != (c.issuer is not None):
                raise ValueError(f"issuer must be set exactly for rwa_premium: {c.span!r}")
        for q in self.expected_quarantined:
            if q not in self.text:
                raise ValueError(f"quarantined text not in text: {q!r}")
        return self


def render_schema() -> str:
    """The JSON Schema for one dataset line, serialised deterministically."""
    return json.dumps(EvalSample.model_json_schema(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8")
    sys.stdout.write(f"wrote {SCHEMA_PATH}\n")
