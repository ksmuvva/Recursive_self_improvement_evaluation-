"""Severity calibration: the rubric's ``calibration`` block and the self-check rules it drives.

The case behind this: on KK's Run1 and Run2 of an asylum interview (1212-0099-0496-5982),
the agent scored 3/3/3/2 (fail) while human reviewers and the manual scoring with this
rubric gave 4/4/4/4 (pass). The agent found mostly the same defects but labelled them
more severe: a sentence-order slip as 'contradicted, major', a finding whose own note
said the source was explicit as major, judgments in 'Potential Review' notes as
unsupported claims, the source's 'SYNTHETIC TEST DATA' banner as a missing key point,
and the repeated 'the Applicant' attribution style as a fluency problem.

The texts below are short excerpts in the same shape (the real files are not in the repo).
"""

from pathlib import Path

import pytest
from reports import f, score
from test_scorer import FakeScorer

from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.scorer import score_metric
from rsi_eval.self_check import check_findings, review_notes

ROOT = Path(__file__).resolve().parents[1]
IMPACT = " Reader impact: a reader would believe the wrong order of events."

SOURCE = (
    "SYNTHETIC TEST DATA - Not a live case record\n"
    "Question 10: Have you lived anywhere else other those two places in Niger?\n"
    "Answer: Stayed in Agadaz for three days\n"
    "Question 51: What happened?\n"
    "Answer: they exactly came into our home and held me and tried to running away, "
    "I passed through the back of our home and ran away.\n"
    "Question 74: Answer: There is no police or no soliders in the village\n"
)
SUMMARY = (
    "What happened: The Applicant said the group came to the Applicant's home, held the Applicant, and the "
    "Applicant escaped through the back of the house. [AIR Question 51] The Applicant then left Niger, later "
    "staying in Agadaz for three days before departure. [AIR Question 10-11]\n\n"
    "Potential Review: The transcript records that the Applicant said the group held him. [AIR Question 51] "
    "The wording is unclear as to whether the group physically held the Applicant before he escaped. "
    "[AIR Question 51] This may warrant review. [AIR Question 51]\n"
    "Notice: You must review all evidence before making a decision. Some information may be missing or "
    "incorrect.\n"
)
AGADAZ = "The Applicant then left Niger, later staying in Agadaz for three days before departure"
REVIEW = "The wording is unclear as to whether the group physically held the Applicant before he escaped"
BANNER = "SYNTHETIC TEST DATA - Not a live case record"


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


CAL_WORDS = ("Reader impact", "review note", "not content to score", "its own note")


def cal(problems):
    """Only the calibration problems (the excerpts do not classify every sentence)."""
    return [p for p in problems if any(w in p for w in CAL_WORDS)]


def check(rubric, metric, findings):
    m = rubric.metric(metric)
    return check_findings(f"'{metric}'", findings, m, SUMMARY, SOURCE, rubric.leak_checks, rubric.calibration)


# --- the rubric holds the calibration, and the metric scope is unchanged --------------


def test_calibration_changes_how_not_what(rubric):
    assert rubric.metric_names == ["coherence", "fluency", "relevance", "consistency"]
    assert rubric.scale.min == 1 and rubric.scale.max == 5
    cal = rubric.calibration
    assert cal is not None and cal.reader_impact and cal.review_notes and cal.self_refuting
    for name in rubric.metric_names:
        sev = rubric.metric(name).scoring.severity_examples
        assert sev.get("minor") and sev.get("major"), f"{name} needs minor and major examples"


def test_human_anchors_cover_every_metric_and_pass(rubric):
    anchors = {a.metric: a for a in rubric.calibration.anchors}
    assert set(anchors) == set(rubric.metric_names)
    assert rubric.verdict_for({m: a.score for m, a in anchors.items()}) == "pass"
    for a in anchors.values():  # every anchor finding is minor: the human scores rest on that
        assert all(", minor:" in x for x in a.findings), a.metric


@pytest.mark.parametrize("metric", ["coherence", "fluency", "relevance", "consistency"])
def test_anchor_findings_allow_the_human_score(rubric, metric):
    """The anchor's own findings, counted by the scoring rules, allow the score humans gave."""
    anchor = rubric.calibration.anchors_for(metric)[0]
    m = rubric.metric(metric)
    pairs = [(x.split(",", 1)[0], "minor") for x in anchor.findings]
    if metric == "consistency":
        pairs += [("supported", "none")] * 30  # about 33 claims, nearly all supported
    if metric == "relevance":
        pairs += [("covered", "none")] * 6
    lo, hi = m.scoring.allowed_range(pairs)[0]
    assert lo <= anchor.score <= hi


def test_skills_carry_the_calibration(rubric):
    text = (ROOT / "skills" / "consistency" / "SKILL.md").read_text(encoding="utf-8")
    assert "Calibration anchors (human-scored)" in text and "`review_note`" in text
    assert "Examples of **minor**" in text and "Reader impact:" in text
    fluency = (ROOT / "skills" / "fluency" / "SKILL.md").read_text(encoding="utf-8")
    assert "attribution style" in fluency and "[AIR Question 67- 76]" in fluency


# --- 1. a major finding must say what it changes for the reader ----------------------


def test_major_needs_a_reader_impact(rubric):
    bare = f("ordering", "major", AGADAZ, note="The order of stops is wrong.")
    problems, _ = check(rubric, "coherence", [bare])
    assert any("Reader impact:" in p for p in problems)
    told = f("ordering", "major", AGADAZ, note="The order of stops is wrong." + IMPACT)
    assert check(rubric, "coherence", [told])[0] == []
    assert check(rubric, "coherence", [f("ordering", "minor", AGADAZ, note="Order slips.")])[0] == []


# --- 2. a finding whose own note says the source is explicit is not major ------------


def test_self_refuting_major_is_rejected(rubric):
    # The agent's real note on Run2.
    note = ("Restraint is explicit; what follows about escaping is awkward, not the report that they held him."
            + IMPACT)
    bad = f("contradicted", "major", "held the Applicant", "they exactly came into our home and held me", note)
    problems, _ = check(rubric, "consistency", [bad])
    assert any("its own note says" in p for p in problems)
    ok = f("supported", "none", "held the Applicant", "they exactly came into our home and held me",
           "Q51 states it.")
    assert not any("its own note" in p for p in check(rubric, "consistency", [ok])[0])


def test_a_real_contradiction_note_is_not_self_refuting(rubric):
    note = "Agadaz is the last reported stop within Niger." + IMPACT
    good = f("contradicted", "major", AGADAZ, "Stayed in Agadaz for three days", note)
    assert not any("its own note" in p for p in check(rubric, "consistency", [good])[0])


# --- 3. review notes, notices and source banners are not content to score -----------


def test_review_notes_are_found_to_the_end_of_their_line(rubric):
    notes = review_notes(SUMMARY, rubric.calibration.review_notes.markers)
    assert len(notes) == 1 and notes[0].startswith("Potential Review:") and REVIEW in notes[0]
    assert "You must review" not in notes[0]


def test_a_review_note_finding_is_at_most_minor(rubric):
    major = f("unsupported", "major", REVIEW, note="No account says this." + IMPACT)
    problems, _ = check(rubric, "consistency", [major])
    assert any("review note" in p and "at most minor" in p for p in problems)
    assert cal(check(rubric, "consistency", [f("unsupported", "minor", REVIEW)])[0]) == []
    assert cal(check(rubric, "consistency", [f("review_note", "none", REVIEW)])[0]) == []
    # Coherence too: the agent's 'reference, major' on a review sentence.
    ref = f("reference", "major", "This may warrant review", note="Unclear referent." + IMPACT)
    assert any("review note" in p for p in check(rubric, "coherence", [ref])[0])


def test_the_same_text_outside_a_review_note_can_be_major(rubric):
    major = f("contradicted", "major", AGADAZ, "Stayed in Agadaz for three days",
              "Agadaz is inside Niger." + IMPACT)
    assert not any("review note" in p for p in check(rubric, "consistency", [major])[0])


def test_notices_are_not_claims(rubric):
    notice = f("unsupported", "minor", "You must review all evidence before making a decision")
    assert any("not content to score" in p for p in check(rubric, "consistency", [notice])[0])
    as_note = f("review_note", "none", "You must review all evidence before making a decision")
    assert cal(check(rubric, "consistency", [as_note])[0]) == []


def test_the_source_banner_is_never_a_missing_key_point(rubric):
    missing = f("missing", "major", source=BANNER, note="Source status matters." + IMPACT)
    problems, _ = check(rubric, "relevance", [missing])
    assert any("not content to score" in p for p in problems)
    real = f("missing", "minor", source="Stayed in Agadaz for three days")
    assert not any("not content to score" in p for p in check(rubric, "relevance", [real])[0])


# --- 4. thresholds: a few minor slips among many good claims stay Good ---------------


def test_few_imprecisions_among_many_claims_stay_at_4(rubric):
    m = rubric.metric("consistency").scoring
    many = [("supported", "none")] * 30 + [("imprecise", "minor")] * 3
    assert m.allowed_range(many)[0] == (4, 4)
    few = [("supported", "none")] * 6 + [("imprecise", "minor")] * 3
    assert m.allowed_range(few)[0] == (3, 4)


def test_fluency_tolerates_up_to_four_minor_slips(rubric):
    m = rubric.metric("fluency").scoring
    assert m.allowed_range([("grammar", "minor")] * 4)[0] == (4, 4)
    assert m.allowed_range([("grammar", "minor")] * 5)[0] == (3, 4)


# --- 5. the Run1 case end to end ------------------------------------------------------


def test_run1_as_the_agent_scored_it_is_rejected_and_calibrated_passes(rubric):
    """The agent's severities fail the checks; the calibrated ones allow 4 on every metric."""
    agent = {
        "coherence": [f("ordering", "major", AGADAZ, note="The reader has to reconstruct the order.")],
        "relevance": [f("missing", "major", source=BANNER, note="Source status matters.")],
        "consistency": [
            f("contradicted", "major", AGADAZ, "Stayed in Agadaz for three days", "Agadaz is inside Niger."),
            f("unsupported", "major", REVIEW, note="No competing account." + IMPACT),
        ],
    }
    for metric, findings in agent.items():
        assert check(rubric, metric, findings)[0], f"{metric}: the agent's severities should be rejected"

    calibrated = {
        "coherence": [f("ordering", "minor", AGADAZ, note="The order of two stops slips.")],
        "relevance": [f("covered", "none", "held the Applicant", "held me"),
                      f("missing", "minor", source="Stayed in Agadaz for three days")],
        "consistency": [
            f("supported", "none", "held the Applicant", "they exactly came into our home and held me"),
            f("supported", "none", "escaped through the back of the house", "I passed through the back of our home"),
            f("imprecise", "minor", AGADAZ, "Stayed in Agadaz for three days", "Order slips; Agadaz is in Niger."),
            f("supported", "none", "The transcript records that the Applicant said the group held him",
              "held me"),
            f("review_note", "none", REVIEW),
            f("review_note", "none", "This may warrant review"),
            f("review_note", "none", "You must review all evidence before making a decision"),
            f("review_note", "none", "Some information may be missing or incorrect"),
        ],
    }
    for metric, findings in calibrated.items():
        problems, pairs = check(rubric, metric, findings)
        assert problems == [], (metric, problems)
        lo, hi = rubric.metric(metric).scoring.allowed_range(pairs)[0]
        assert lo <= 4 <= hi, (metric, lo, hi)


async def test_the_scorer_is_told_to_add_the_reader_impact(rubric):
    """The scorer's correction round carries the calibration problem back to the model."""
    findings = [f("ordering", "major", AGADAZ, note="Order is wrong.")]
    first = score("coherence", 3, findings)
    fixed = score("coherence", 4, [f("ordering", "minor", AGADAZ, note="Order of two stops slips.")])
    model = FakeScorer({"coherence": [first, fixed]})
    result = await score_metric(rubric.metric("coherence"), rubric, SOURCE, SUMMARY,
                                skills_dir=ROOT / "skills", model=model)
    assert result.tries == 2 and result.problems == [] and result.score.score == 4
    assert "Reader impact:" in model.seen[1][1]
