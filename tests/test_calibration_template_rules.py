"""Round 3: the template's section-by-section restatement, and real problems still costing points.

The rules added in this round are guidance in the scoring layer (the scorer model decides whether a
repeat is the template's own restatement). What code does enforce is the range a score must fall in
for the findings recorded. These tests drive the real scorer path with a fake model and check that a
summary with a real misordering, omission or contradiction is still held to 3 or lower, and that the
template restatement alone can never take a score below 4.

The texts are short invented excerpts in the shape of a template asylum-interview summary.
Only fakes are used: no model is called.
"""

from pathlib import Path

import pytest
from reports import f, score
from test_scorer import FakeScorer

from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.scorer import score_metric
from rsi_eval.self_check import describe_range

ROOT = Path(__file__).resolve().parents[1]
IMPACT = " Reader impact: a reader would follow the events in the wrong order."

SOURCE = (
    "Question 20: Why do you fear return? Answer: The police arrested me after the march and beat me.\n"
    "Question 21: When was the march? Answer: In March 2023.\n"
    "Question 22: What happened after? Answer: I was released after two days and left the country in May 2023.\n"
)
SUMMARY = (
    "Basis of claim\nThe Applicant fears the police, who arrested and beat him after a march in March 2023. "
    "[AIR Question 20-21]\n"
    "Current fear of harm\nThe Applicant fears the police, who arrested and beat him after the march. [AIR Question 20]\n"
    "Background of claim\nThe Applicant left the country in May 2023. He was released after two days. "
    "[AIR Question 22]\n"
)
REPEAT = "The Applicant fears the police, who arrested and beat him after the march"
MISORDER = "The Applicant left the country in May 2023. He was released after two days"


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


async def run(rubric, metric, *answers):
    model = FakeScorer({metric: list(answers)})
    result = await score_metric(rubric.metric(metric), rubric, SOURCE, SUMMARY,
                                skills_dir=ROOT / "skills", model=model)
    return result, model


# --- the guidance reached the skills the scorers read ---------------------------------------


def test_skills_carry_the_template_rules():
    co = (ROOT / "skills" / "coherence" / "SKILL.md").read_text(encoding="utf-8")
    rel = (ROOT / "skills" / "relevance" / "SKILL.md").read_text(encoding="utf-8")
    cons = (ROOT / "skills" / "consistency" / "SKILL.md").read_text(encoding="utf-8")
    assert "Restatement that the template's fixed sections call for" in co
    assert "Still an `ordering` finding" in co  # the exemption names what it does not cover
    assert "at most one minor `redundant` finding for all of it together" in rel
    assert "Examples of **critical**" in cons and "Documents listed under a documentation heading" in cons


# --- a real misordering is still held to 3 or lower ------------------------------------------


async def test_a_5_with_a_real_misordering_is_sent_back_and_lands_at_3(rubric):
    major = [f("ordering", "major", MISORDER, note="Departure before release." + IMPACT)]
    first = score("coherence", 5, major)
    second = score("coherence", 3, major)
    result, model = await run(rubric, "coherence", first, second)
    assert result.tries == 2 and result.problems == [] and result.score.score == 3
    assert "outside" in model.seen[1][1]  # the first answer was rejected for its range
    assert result.allowed == describe_range(2, 3)


async def test_a_misordering_kept_at_5_stays_a_problem(rubric):
    major = [f("ordering", "major", MISORDER, note="Departure before release." + IMPACT)]
    result, _ = await run(rubric, "coherence", score("coherence", 5, major), score("coherence", 5, major))
    assert result.problems and any("outside" in p for p in result.problems)


async def test_the_template_restatement_alone_never_goes_below_4(rubric):
    """At most one minor finding for the restatement: 4 is allowed, 3 is not."""
    one = [f("redundant", "minor", REPEAT, note="Basis and Current fear repeat the arrest.")]
    covered = [f("covered", "none", "arrested and beat him after a march in March 2023",
                 "The police arrested me after the march and beat me")]
    result, model = await run(rubric, "relevance", score("relevance", 3, covered + one),
                              score("relevance", 4, covered + one))
    assert "outside" in model.seen[1][1]
    assert result.score.score == 4 and result.problems == []
    no_finding = await run(rubric, "coherence", score("coherence", 5, []))
    assert no_finding[0].score.score == 5 and no_finding[0].problems == []


# --- a real omission or contradiction is still held to 3 or lower -----------------------------


def test_a_missing_central_point_allows_at_most_3(rubric):
    s = rubric.metric("relevance").scoring
    pairs = [("covered", "none")] * 4 + [("missing", "major")]
    _, hi = s.allowed_range(pairs)[0]
    assert hi <= 3
    assert s.allowed_range(pairs + [("missing", "major")])[0] == (2, 2)


def test_a_contradiction_allows_at_most_3_and_a_critical_one_gives_1(rubric):
    s = rubric.metric("consistency").scoring
    claims = [("supported", "none")] * 6
    assert s.allowed_range(claims + [("contradicted", "major")])[0][1] <= 3
    assert s.allowed_range(claims + [("contradicted", "critical")])[0] == (1, 1)


@pytest.mark.parametrize("metric,label", [("coherence", "ordering"), ("fluency", "syntax"),
                                          ("relevance", "missing"), ("consistency", "contradicted")])
def test_every_metric_still_reaches_1_and_2(rubric, metric, label):
    s = rubric.metric(metric).scoring
    claims = [("supported", "none")] * 3 if metric == "consistency" else []
    assert s.allowed_range(claims + [(label, "critical")])[0] == (1, 1)
    assert s.allowed_range(claims + [(label, "major")] * 3)[0][0] <= 2
