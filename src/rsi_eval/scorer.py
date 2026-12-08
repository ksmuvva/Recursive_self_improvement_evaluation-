"""Score one summary on the rubric metrics with a model that follows each metric's skill.

For every metric, a scoring model gets the metric's SKILL.md (definition,
anchors, SME steps, finding labels, severity, scoring rules, worked example),
the rubric's principles, the source and summary texts, and the lessons earlier
trusted runs recorded (the same ones the agent sees). It returns a
``CriterionScore``: findings with quotes, chain-of-thought reasoning, the
candidate scores it weighed (tree of thought), the score and a rationale.

Its answer is then checked by code against the rubric, exactly as
``submit_evaluation`` will check it: quotes must be in the texts, labels and
severities must be valid, and the score must lie in the range its findings
allow. If the check fails, the model gets the problems and one more try.
Whatever remains is returned with the score, so the agent can see it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from agents import Agent, Runner

from .leaks import describe as describe_leaks
from .leaks import scan as scan_leaks
from .report import CriterionScore
from .rubric import Metric, Rubric
from .self_check import check_findings, describe_range

MAX_TRIES = 2  # first answer plus one corrected answer

SCORER_INSTRUCTIONS = """\
You score one summary on one metric of the SME rubric. Follow the metric's skill
below exactly: it is your procedure. Work in this order:
1. Record findings with exact quotes copied from the texts, using only the skill's
   finding labels and severities.
2. Write your chain of thought in `reasoning`, one step per line, following the
   skill's steps.
3. Weigh at least two candidate scores in `candidates` (tree of thought), each
   with a case for and a case against, citing the anchor wording.
4. Choose `score` inside the range the skill's scoring rules give for your
   findings, and explain the choice in `rationale`.
Judge this summary against its own source only. Do not judge anything outside
this metric's scope.
"""


@dataclass
class MetricResult:
    score: CriterionScore | None
    allowed: str | None = None  # e.g. "2 to 3"
    problems: list[str] = field(default_factory=list)  # left after the last try
    tries: int = 0
    error: str | None = None


def skill_text(skills_dir: Path | None, metric: Metric) -> str:
    if skills_dir is not None:
        path = skills_dir / metric.skill / "SKILL.md"
        if path.is_file():
            return path.read_text(encoding="utf-8")
    # No skill file: fall back to the rubric's own wording.
    anchors = "\n".join(f"- {k} {a.label}: {a.description}" for k, a in metric.anchors.items())
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(metric.steps, 1))
    return f"# {metric.name}\n\n{metric.criteria}\n\nAnchors:\n{anchors}\n\nSteps:\n{steps}\n"


def leak_metrics(rubric: Rubric) -> set[str]:
    """Metrics that record leaks (fluency, relevance) or cover leaked text (consistency)."""
    leaks = rubric.leak_checks
    if leaks is None:
        return set()
    return {k.metric for k in leaks.kinds} | {leaks.no_claim_metric}


def leak_skill_text(skills_dir: Path | None, rubric: Rubric) -> str:
    leaks = rubric.leak_checks
    if leaks is None or skills_dir is None:
        return ""
    path = skills_dir / leaks.skill / "SKILL.md"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _input(metric: Metric, source_text: str | None, summary_text: str, rubric: Rubric) -> str:
    principles = "\n".join(f"- {p}" for p in rubric.principles)
    parts = [f"Metric: {metric.name}", f"Scoring principles:\n{principles}" if principles else ""]
    if metric.name != "fluency" and source_text is not None:  # fluency is judged on the summary alone
        parts.append(f"<source>\n{source_text}\n</source>")
    parts.append(f"<summary>\n{summary_text}\n</summary>")
    if metric.name in leak_metrics(rubric):
        # Code has already checked each pattern hit against the source, so fluency needs no source.
        parts.append(f"<leak_scan>\n{describe_leaks(scan_leaks(summary_text, source_text, rubric.leak_checks))}"
                     f"\n</leak_scan>")
    parts.append(f"Return the CriterionScore for `{metric.name}`.")
    return "\n\n".join(p for p in parts if p)


def lessons_text(lessons: list[str] | None) -> str:
    """Lessons from earlier trusted runs, as the scorers see them. Empty when there are none."""
    if not lessons:
        return ""
    lines = [
        "# Lessons from earlier runs",
        "Recorded by this evaluator in earlier runs that passed the self-check. Apply a lesson only",
        "when it concerns this metric and this kind of summary. The skill above always wins: a lesson",
        "never changes a definition, anchor, finding label or scoring rule.",
    ]
    return "\n".join(lines + [f"- {lesson}" for lesson in lessons])


def build_scorer(metric: Metric, skills_dir: Path | None, model: Any, extra_skill: str = "",
                 lessons: list[str] | None = None) -> Agent:
    instructions = SCORER_INSTRUCTIONS + "\n\n# Skill\n\n" + skill_text(skills_dir, metric)
    if extra_skill:
        instructions += "\n\n# Supporting skill\n\n" + extra_skill
    if lessons:
        instructions += "\n\n" + lessons_text(lessons)
    kwargs: dict[str, Any] = dict(
        name=f"{metric.name}_scorer",
        instructions=instructions,
        output_type=CriterionScore,
    )
    if model is not None:
        kwargs["model"] = model
    return Agent(**kwargs)


async def score_metric(
    metric: Metric, rubric: Rubric, source_text: str | None, summary_text: str,
    *, skills_dir: Path | None = None, model: Any = None, max_tries: int = MAX_TRIES,
    say: Callable[[str], None] | None = None, lessons: list[str] | None = None,
) -> MetricResult:
    say = say or (lambda _text: None)
    extra = leak_skill_text(skills_dir, rubric) if metric.name in leak_metrics(rubric) else ""
    scorer = build_scorer(metric, skills_dir, model, extra, lessons)
    prompt = _input(metric, source_text, summary_text, rubric)
    result = MetricResult(score=None)
    feedback = ""
    for attempt in range(1, max_tries + 1):
        result.tries = attempt
        say(f"{metric.name}: scoring with its skill" + (f" (correction {attempt - 1})" if attempt > 1 else ""))
        try:
            run = await Runner.run(scorer, prompt + feedback, max_turns=3)
        except Exception as exc:  # report it; the agent decides what to do
            result.error = f"{type(exc).__name__}: {exc}"
            say(f"{metric.name}: error {result.error}")
            return result
        score: CriterionScore = run.final_output
        score.criterion = metric.name
        problems, pairs = check_findings(f"'{metric.name}'", score.findings, metric, summary_text, source_text,
                                         rubric.leak_checks, rubric.calibration)
        if pairs is not None:
            (lo, hi), rule, _ = metric.scoring.allowed_range(pairs)
            result.allowed = describe_range(lo, hi)
            if not lo <= score.score <= hi:
                problems.append(f"Score {score.score} is outside the {result.allowed} its findings allow "
                                f"({rule.why if rule else ''}).")
        if len(score.reasoning) < 2 or len({c.score for c in score.candidates}) < 2:
            problems.append("Give at least two reasoning steps and at least two distinct candidate scores.")
        result.score, result.problems = score, problems
        allowed = f" (allowed {result.allowed})" if result.allowed else ""
        say(f"{metric.name}: {score.score}{allowed}"
            + (f", {len(problems)} check problem(s)" if problems else ", checks passed"))
        if not problems:
            break
        feedback = ("\n\nYour previous answer was:\n" + score.model_dump_json()
                    + "\n\nIt failed these checks. Fix them and answer again:\n"
                    + "\n".join(f"- {p}" for p in problems))
    return result


async def score_summary(
    rubric: Rubric, source_text: str | None, summary_text: str, metrics: list[Metric],
    *, skills_dir: Path | None = None, model: Any = None, say: Callable[[str], None] | None = None,
    lessons: list[str] | None = None,
) -> dict[str, MetricResult]:
    """Score every metric, one scoring model call per metric, run concurrently."""
    results = await asyncio.gather(*[
        score_metric(m, rubric, source_text, summary_text, skills_dir=skills_dir, model=model, say=say,
                     lessons=lessons)
        for m in metrics
    ])
    return {m.name: r for m, r in zip(metrics, results)}
