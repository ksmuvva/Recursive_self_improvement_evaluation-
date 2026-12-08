"""The evaluation report the agent submits.

Fields have no defaults on purpose: the agent's tool schema is strict, so every
field is required and "not applicable" is expressed as ``null`` or an empty list.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# "not_scored" is for a run where the user left summary scoring out: the summary is listed, not judged.
Verdict = Literal["pass", "needs_improvement", "fail", "not_scored"]
NOT_SCORED = "not_scored"
RunRelation = Literal["equivalent", "minor_differences", "materially_different"]


class ScoreCandidate(BaseModel):
    """One branch of the tree of thought: a score that was considered."""

    score: int = Field(description="A candidate score, 1 to 5")
    case_for: str = Field(description="Evidence and anchor wording that support this score")
    case_against: str = Field(description="Evidence and anchor wording that argue against it")


Severity = Literal["none", "minor", "major", "critical"]


class Finding(BaseModel):
    """One piece of evidence behind a metric score, e.g. one claim checked against the source."""

    label: str = Field(
        description="A finding label from the metric's skill, e.g. supported, contradicted, missing, transition"
    )
    severity: Severity = Field(
        description="none for an 'ok' label; otherwise minor, major or critical as the skill defines them"
    )
    summary_quote: str | None = Field(description="Exact words from the summary, or null")
    source_quote: str | None = Field(description="Exact words from the source, or null")
    note: str = Field(description="What the finding is, in one sentence. For a major or critical "
                      "finding, end with 'Reader impact:' and what it changes for the reader.")


class CriterionScore(BaseModel):
    """Fields are in the order to work in: evidence, reasoning, candidates, then the score."""

    criterion: str = Field(description="Metric name from the rubric, e.g. coherence, fluency, relevance, consistency")
    findings: list[Finding] = Field(
        description="The evidence, as the metric's skill asks for it. Every point below 5 needs a problem finding."
    )
    reasoning: list[str] = Field(
        description="Chain of thought: the metric's assessment steps worked through in order, with evidence."
    )
    candidates: list[ScoreCandidate] = Field(
        description="Tree of thought: at least two candidate scores considered, including the chosen one."
    )
    score: int = Field(description="1 (very poor) to 5 (very good), within the range the findings allow")
    rationale: str = Field(description="Why the chosen score beat the other candidates")


class Issue(BaseModel):
    kind: str = Field(
        description="e.g. hallucination, contradiction, omission, distortion, redundancy, style"
    )
    summary_quote: str | None = Field(
        description="Exact text copied from the summary, or null for an omission."
    )
    source_quote: str | None = Field(
        description="Exact text copied from the source that proves the issue, or null if none applies."
    )
    explanation: str


class RunEvaluation(BaseModel):
    summary_file: str = Field(description="Summary file name as listed in inventory.json")
    run: int | None = Field(description="Run number, e.g. 1 for Run1_summary, or null")
    scores: list[CriterionScore]
    verdict: Verdict
    issues: list[Issue]


class PairwiseComparison(BaseModel):
    run_a: str = Field(description="Summary file name")
    run_b: str = Field(description="Summary file name")
    relation: RunRelation
    shared_points: list[str]
    only_in_a: list[str]
    only_in_b: list[str]
    contradictions: list[str]
    better_run: str | None = Field(description="Summary file that is better overall, or null if tied")
    explanation: str


class SourceEvaluation(BaseModel):
    source_file: str = Field(description="Source file name as listed in inventory.json")
    runs: list[RunEvaluation]
    comparisons: list[PairwiseComparison] = Field(
        description="Pairwise run comparisons; empty when the source has only one summary."
    )
    trend: str | None = Field(
        description="How quality changes across runs (e.g. Run1 -> Run3), or null for one run."
    )


class EvaluationReport(BaseModel):
    evaluations: list[SourceEvaluation]
    unmatched_sources: list[str] = Field(description="Sources with no summary")
    unmatched_summaries: list[str] = Field(description="Summaries with no source")
    refined_summaries: list[str] = Field(
        description="Files written to output/refined/ in this run; empty unless refining is on."
    )
    self_critique: str = Field(
        description="What you checked and corrected in your own evaluation before submitting."
    )
    lessons: list[str] = Field(
        description="Short, reusable lessons for future evaluations (mistakes caught, patterns seen)."
    )


def unreliable_runs(report: EvaluationReport, unresolved: list[str]) -> set[tuple[str, str]]:
    """(source, summary) pairs whose scores rest on a submission that never passed the self-check.

    A problem names its run as "<source> / <summary>: ...". A problem that names no
    run (a missing summary, an empty self-critique) makes every run unreliable.
    """
    runs = {(ev.source_file, run.summary_file) for ev in report.evaluations for run in ev.runs}
    bad: set[tuple[str, str]] = set()
    for problem in unresolved:
        hit = {r for r in runs if problem.startswith(f"{r[0]} / {r[1]}:")}
        if not hit:
            return runs
        bad |= hit
    return bad
