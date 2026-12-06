"""The scoring rubric: which metrics every summary is scored on, and how.

The default rubric is ``rubric/sme_metrics.json``: the SME metrics end users
score summaries on (coherence, fluency, relevance, consistency, each 1 to 5).
Each metric names the skill in ``skills/`` that holds its full procedure.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

DEFAULT_RUBRIC = Path("rubric/sme_metrics.json")
_REPO_ROOT = Path(__file__).resolve().parents[2]


class Anchor(BaseModel):
    label: str
    description: str


class Metric(BaseModel):
    name: str
    skill: str
    short: str
    needs_source: bool
    criteria: str
    anchors: dict[str, Anchor]
    steps: list[str]
    notes: str = ""


class VerdictRule(BaseModel):
    description: str
    pass_if_all_at_least: int
    fail_if_any_at_most: int


class Scale(BaseModel):
    min: int
    max: int
    bands: dict[str, list[int]]
    labels: dict[str, str]


class Rubric(BaseModel):
    name: str
    source: str = ""
    scale: Scale
    verdict_rule: VerdictRule
    metrics: list[Metric]

    @property
    def metric_names(self) -> list[str]:
        return [m.name for m in self.metrics]

    def verdict_for(self, scores: dict[str, int]) -> str:
        values = list(scores.values())
        if any(v <= self.verdict_rule.fail_if_any_at_most for v in values):
            return "fail"
        if all(v >= self.verdict_rule.pass_if_all_at_least for v in values):
            return "pass"
        return "needs_improvement"

    def band_for(self, score: int) -> str:
        for band, rng in self.scale.bands.items():
            if rng[0] <= score <= rng[-1]:
                return band
        return ""


def load_rubric(path: Path | None) -> Rubric | None:
    """Load a rubric; a relative path is tried from the working folder, then the repo root."""
    if path is None:
        return None
    if not path.is_file() and not path.is_absolute() and (_REPO_ROOT / path).is_file():
        path = _REPO_ROOT / path
    if not path.is_file():
        return None
    return Rubric.model_validate(json.loads(path.read_text(encoding="utf-8")))
