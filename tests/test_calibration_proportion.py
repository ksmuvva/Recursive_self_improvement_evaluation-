"""Second calibration case: consistency depends on how many claims are wrong, not only on whether any are.

The case behind this: on the LLM_API_Output summary of 1212-0099-0612-7804 (a synthetic asylum
interview, about 48 claims), the agent scored consistency 2 for two overstatements ('they were
... threatened' for two detainees when only the applicant reported threats; 'she also described
fear arising from religious activities' when she gave no other reason for asylum). Human
reviewers gave 5, the manual scoring 4. Under the old rules any two major findings forced 2.
The SME anchors separate 2 ('multiple factual errors ... that reduce confidence') from 3 ('some
factual inconsistencies ... overall account remains broadly accurate'), and the rules now follow
that: one or two non-reversal majors among many supported claims are 3, and the severity
guidance makes both slips minor, so 4. No live model run checks this (the cloud blocks OpenAI).
"""

from pathlib import Path

import pytest

from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.skill_builder import GUIDANCE, build_skills, load_guidance

ROOT = Path(__file__).resolve().parents[1]
OK = ("supported", "none")


@pytest.fixture(scope="module")
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


def allowed(rubric, metric, findings):
    return rubric.metric(metric).scoring.allowed_range(findings)[0]


@pytest.mark.parametrize("findings, expected, why", [
    ([OK] * 46 + [("implied_unflagged", "major")] * 2, (3, 3), "two overstatements among 46 supported: the agent's 2 is no longer allowed"),
    ([OK] * 47 + [("implied_unflagged", "major")], (3, 3), "one major among 47 supported"),
    ([OK] * 46 + [("imprecise", "minor")] * 2, (4, 4), "the same two slips judged minor: 4"),
    ([OK] * 45 + [("unsupported", "major")] * 3, (2, 2), "three majors are 'multiple factual errors'"),
    ([OK] * 10 + [("unsupported", "major")] * 2, (2, 2), "two majors in a short summary (a sixth of its claims)"),
    ([OK] * 46 + [("contradicted", "major"), ("unsupported", "major")], (2, 3), "a reversal plus another major may be 2"),
    ([OK] * 47 + [("contradicted", "major")], (2, 3), "one reversal: 2 only if it is the central fact"),
    ([OK] * 5 + [("unsupported", "major")], (2, 3), "one major in a short summary: unchanged"),
])
def test_consistency_range_depends_on_the_share_of_claims_wrong(rubric, findings, expected, why):
    assert allowed(rubric, "consistency", findings) == expected, why


def test_minor_findings_never_dilute_the_major_share(rubric):
    """Recording more minor problems must not move two majors from 2 up to 3."""
    base = [OK] * 18 + [("unsupported", "major")] * 2  # share 2/20 = 0.1
    assert allowed(rubric, "consistency", base) == (2, 2)
    assert allowed(rubric, "consistency", base + [("imprecise", "minor")] * 5) == (2, 2)


def test_counts_include_major_share_and_severity_by_label(rubric):
    c = rubric.metric("consistency").scoring.counts(
        [OK] * 7 + [("imprecise", "minor"), ("contradicted", "major"), ("unsupported", "major")])
    assert c["major_share"] == pytest.approx(2 / 9)
    assert c["major:contradicted"] == 1 and c["minor:imprecise"] == 1


def test_guidance_reaches_the_skills(rubric):
    skills = build_skills(rubric, load_guidance(ROOT / GUIDANCE))
    cons, flu, rel = skills["consistency"], skills["fluency"], skills["relevance"]
    assert "major share at least 0.1" in cons and "major `contradicted`" in cons
    assert "only the applicant said 'they threatened me'" in cons
    assert "Framing words" in cons
    assert "Application registration card (ARC): Application registration card (ARC)" in flu
    assert "would read more naturally" in flu
    assert "just my opinion" in rel


def test_anchors_for_the_second_pair(rubric):
    raw = rubric.model_dump() if hasattr(rubric, "model_dump") else {}
    anchors = (raw.get("calibration") or {}).get("anchors") or []
    mine = {a["metric"]: a["score"] for a in anchors if "1212-0099-0612-7804" in a["case"]}
    assert mine == {"consistency": 4, "relevance": 4, "fluency": 4}


def test_sme_wording_is_unchanged(rubric):
    """Only the scoring changed: the anchor text of every metric is the SME text."""
    cons = rubric.metric("consistency")
    assert cons.anchors["2"].description.startswith("The summary includes multiple factual errors")
    assert cons.anchors["3"].description.endswith("though the overall account remains broadly accurate.")
