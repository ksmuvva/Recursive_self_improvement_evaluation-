"""The scoring rubric: which metrics every summary is scored on, and how.

The default rubric is ``rubric/sme_metrics.json``: the SME metrics end users
score summaries on (coherence, fluency, relevance, consistency, each 1 to 5).
Each metric names the skill in ``skills/`` that holds its full procedure.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

DEFAULT_RUBRIC = Path("rubric/sme_metrics.json")
_REPO_ROOT = Path(__file__).resolve().parents[2]


class Anchor(BaseModel):
    label: str
    description: str


QuoteRule = Literal["required", "optional", "none"]
SEVERITIES = ("minor", "major", "critical")


class FindingLabel(BaseModel):
    """One kind of finding for a metric, e.g. consistency's ``contradicted``."""

    name: str
    kind: Literal["ok", "problem"]
    meaning: str
    summary_quote: QuoteRule
    source_quote: QuoteRule
    default_severity: str | None = None


class Bound(BaseModel):
    min: float | None = None
    max: float | None = None

    def holds(self, value: float) -> bool:
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)


class ScoreRule(BaseModel):
    """If every count in ``when`` is within its bounds, the score must be in ``range``.

    Counts: ``minor``, ``major``, ``critical``, ``problems``, ``findings``,
    ``problem_share`` (problems / findings), ``major_share``, ``label:<name>`` and
    ``<severity>:<label>`` (e.g. ``major:contradicted``).

    ``major_share`` is major and critical problems divided by the findings that are not minor
    problems (fine claims plus serious errors). Minor problems are left out of the denominator so
    that recording one more minor problem can never lower the share and so raise a score.
    """

    when: dict[str, Bound]
    range: tuple[int, int]
    why: str


class Scoring(BaseModel):
    """How to compute a metric's score from evidence. Never changes what the metric means."""

    unit: str
    labels: list[FindingLabel]
    severity: dict[str, str]
    required_labels_any: list[str] = Field(default_factory=list)
    every_sentence_needs_finding: bool = False
    rules: list[ScoreRule]
    boundaries: dict[str, str] = Field(default_factory=dict)
    do_not_penalise: list[str] = Field(default_factory=list)
    edge_cases: list[str] = Field(default_factory=list)
    key_points: str = ""
    source_use: str = ""
    # Concrete examples per severity, so a slip and a real error are told apart the same way every time.
    severity_examples: dict[str, list[str]] = Field(default_factory=dict)

    def label(self, name: str) -> FindingLabel | None:
        return next((lb for lb in self.labels if lb.name == name), None)

    def counts(self, findings: list[tuple[str, str]]) -> dict[str, float]:
        """Counts from (label, severity) pairs."""
        c: dict[str, float] = {s: 0 for s in SEVERITIES}
        c["findings"] = len(findings)
        c["problems"] = 0
        for name, severity in findings:
            c[f"label:{name}"] = c.get(f"label:{name}", 0) + 1
            lb = self.label(name)
            if lb is not None and lb.kind == "problem":
                c["problems"] += 1
                if severity in SEVERITIES:
                    c[severity] += 1
                    c[f"{severity}:{name}"] = c.get(f"{severity}:{name}", 0) + 1
        c["problem_share"] = c["problems"] / c["findings"] if c["findings"] else 0.0
        serious = c["major"] + c["critical"]
        not_minor = c["findings"] - c["minor"]
        c["major_share"] = serious / not_minor if not_minor else 0.0
        return c

    def allowed_range(self, findings: list[tuple[str, str]]) -> tuple[tuple[int, int], ScoreRule | None, dict[str, float]]:
        """The score range the first matching rule allows for these findings."""
        counts = self.counts(findings)
        for rule in self.rules:
            if all(bound.holds(counts.get(key, 0)) for key, bound in rule.when.items()):
                return rule.range, rule, counts
        return (1, 5), None, counts


class Metric(BaseModel):
    name: str
    skill: str
    short: str
    needs_source: bool
    criteria: str
    anchors: dict[str, Anchor]
    steps: list[str]
    notes: str = ""
    scoring: Scoring | None = None


class LeakPattern(BaseModel):
    """A regular expression that flags text a summary may have leaked (searched case-insensitively)."""

    kind: str  # the LeakKind name it signals
    pattern: str
    why: str


class LeakKind(BaseModel):
    """One kind of leak, and the existing metric and finding label it is scored under."""

    name: str
    title: str
    metric: str
    label: str
    issue_kind: str
    definition: str
    examples: list[str]
    not_this: str
    severity: dict[str, str]
    min_severity: str = "minor"  # the self-check rejects a lower severity


class LeakChecks(BaseModel):
    """Instruction and prompt leaks: no new metric, only how to find them and where they are scored."""

    skill: str
    purpose: str
    kinds: list[LeakKind]
    source_rule: str
    not_a_leak: list[str]
    format_hints: dict[str, str]
    code_scan: str
    patterns: list[LeakPattern] = Field(default_factory=list)
    # The ok label that covers leaked text in a metric that checks every sentence (consistency),
    # so one leak does not count against two metrics. It must quote text a leak finding quotes.
    no_claim_metric: str = "consistency"
    no_claim_label: str = "not_a_claim"

    def kind(self, name: str) -> LeakKind | None:
        return next((k for k in self.kinds if k.name == name), None)

    def kind_for_label(self, metric: str, label: str) -> LeakKind | None:
        return next((k for k in self.kinds if k.metric == metric and k.label == label), None)


class ReaderImpact(BaseModel):
    """A serious finding must say, in its note, what it changes for the reader."""

    marker: str = "Reader impact:"
    severities: list[str] = Field(default_factory=lambda: ["major", "critical"])
    rule: str


class ReviewNotes(BaseModel):
    """Reviewer-facing notes inside the summary (e.g. 'Potential Review: ...').

    A note runs from a marker to the end of its line. A problem finding that quotes
    only text inside a note is capped at ``max_severity``.
    """

    markers: list[str]  # regular expressions, searched case-insensitively
    max_severity: str = "minor"
    rule: str


class TextPatterns(BaseModel):
    """Text that is not content to score, found by regular expressions (case-insensitive)."""

    patterns: list[str]
    metrics: list[str]
    labels: list[str] = Field(default_factory=list)  # empty = every problem label of those metrics
    rule: str


class SelfRefuting(BaseModel):
    """A serious finding whose own note says the text is fine is rejected."""

    metrics: list[str]
    severities: list[str] = Field(default_factory=lambda: ["major", "critical"])
    patterns: list[str]
    rule: str


class CalibrationAnchor(BaseModel):
    """A human-scored case: what people gave, and which findings and severities led there."""

    case: str
    metric: str
    score: int
    findings: list[str]
    why: str


class Calibration(BaseModel):
    """Checks that keep severity in line with human scores. Never changes what a metric means."""

    about: str = ""
    reader_impact: ReaderImpact | None = None
    review_notes: ReviewNotes | None = None
    notices: TextPatterns | None = None  # reader-facing notices in the summary (AI-use disclaimers)
    source_banners: TextPatterns | None = None  # file status lines in the source ('SYNTHETIC TEST DATA')
    self_refuting: SelfRefuting | None = None
    anchors: list[CalibrationAnchor] = Field(default_factory=list)

    def anchors_for(self, metric: str) -> list[CalibrationAnchor]:
        return [a for a in self.anchors if a.metric == metric]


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
    principles: list[str] = Field(default_factory=list)
    severity: dict[str, str] = Field(default_factory=dict)
    scale: Scale
    verdict_rule: VerdictRule
    metrics: list[Metric]
    leak_checks: LeakChecks | None = None
    calibration: Calibration | None = None

    @property
    def metric_names(self) -> list[str]:
        return [m.name for m in self.metrics]

    def metric(self, name: str) -> Metric | None:
        name = name.strip().lower()
        return next((m for m in self.metrics if m.name == name), None)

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
