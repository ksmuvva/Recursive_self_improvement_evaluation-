"""How scores are computed from evidence: the rubric's scoring rules and the self-check that applies them."""

import itertools
from pathlib import Path

import pytest
from reports import f, good_report

from rsi_eval.inventory import build_inventory
from rsi_eval.rubric import DEFAULT_RUBRIC, SEVERITIES, load_rubric
from rsi_eval.self_check import EvalContext, validate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


def ctx(sample_dirs, rubric):
    return EvalContext(inventory=build_inventory(*sample_dirs), rubric=rubric)


def scores_of(report, source, run):
    return {s.criterion: s for s in report.evaluations[source].runs[run].scores}


# --- the rules themselves -------------------------------------------------------------


def test_every_metric_has_complete_scoring(rubric):
    for m in rubric.metrics:
        sc = m.scoring
        assert sc is not None, m.name
        names = [lb.name for lb in sc.labels]
        assert len(names) == len(set(names)), m.name
        assert any(lb.kind == "problem" for lb in sc.labels)
        assert set(sc.severity) == set(SEVERITIES), m.name
        assert set(sc.boundaries) == {"1|2", "2|3", "3|4", "4|5"}, m.name
        assert sc.rules[-1].when == {}, f"{m.name}: the last rule must catch everything"
        assert all(1 <= r.range[0] <= r.range[1] <= 5 for r in sc.rules)
        assert set(sc.required_labels_any) <= set(names)
        assert sc.do_not_penalise and sc.edge_cases


def test_no_findings_means_five_and_critical_means_one(rubric):
    for m in rubric.metrics:
        assert m.scoring.allowed_range([])[0] == (5, 5)
        problem = next(lb.name for lb in m.scoring.labels if lb.kind == "problem")
        assert m.scoring.allowed_range([(problem, "critical")])[0] == (1, 1)


def _problem_sets(metric, max_each=3):
    problem = next(lb.name for lb in metric.scoring.labels if lb.kind == "problem")
    ok = next((lb.name for lb in metric.scoring.labels if lb.kind == "ok"), None)
    for minor, major, critical in itertools.product(range(max_each + 1), range(max_each + 1), range(2)):
        findings = ([(problem, "minor")] * minor + [(problem, "major")] * major
                    + [(problem, "critical")] * critical)
        if ok:
            findings += [(ok, "none")] * 6
        yield (minor, major, critical), findings


def test_more_or_worse_problems_never_allow_a_higher_score(rubric):
    """Monotonic: adding a problem, or making one more severe, never raises the allowed range."""
    for m in rubric.metrics:
        ranges = {key: m.scoring.allowed_range(fs)[0] for key, fs in _problem_sets(m)}
        for (mi, ma, cr), (lo, hi) in ranges.items():
            for nxt in ((mi + 1, ma, cr), (mi, ma + 1, cr), (mi, ma, cr + 1)):
                if nxt in ranges:
                    n_lo, n_hi = ranges[nxt]
                    assert n_hi <= hi and n_lo <= lo, f"{m.name}: {nxt} allows more than {(mi, ma, cr)}"


@pytest.mark.parametrize("metric, findings, expected", [
    ("consistency", [("supported", "none")] * 5 + [("imprecise", "minor")], (4, 4)),
    ("consistency", [("supported", "none")] * 5 + [("contradicted", "major")], (2, 3)),
    ("consistency", [("supported", "none")] * 5 + [("unsupported", "major")] * 2, (2, 2)),
    ("consistency", [("supported", "none")] * 2 + [("contradicted", "major")] * 3, (1, 2)),
    ("fluency", [("spelling", "minor")] * 8, (2, 3)),
    ("relevance", [("covered", "none")] * 3 + [("peripheral", "minor")] * 3, (3, 4)),
])
def test_rule_examples(rubric, metric, findings, expected):
    assert rubric.metric(metric).scoring.allowed_range(findings)[0] == expected


# --- the self-check applies them ------------------------------------------------------


def test_score_must_fit_its_findings(sample_dirs, rubric):
    r = good_report()
    scores_of(r, 0, 1)["consistency"].score = 3  # three major errors allow 1 to 2
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("'consistency' is 3" in p and "allow 1 to 2" in p for p in problems)


def test_a_lower_score_needs_a_finding(sample_dirs, rubric):
    r = good_report()
    s = scores_of(r, 0, 0)["coherence"]
    s.findings = []  # a 4 with no problem recorded
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("'coherence' is 4" in p and "no problems" in p and "allow 5" in p for p in problems)


def test_findings_are_checked(sample_dirs, rubric):
    r = good_report()
    s = scores_of(r, 0, 0)
    s["coherence"].findings.append(f("waffle", "minor", "linked 120 households"))
    s["relevance"].findings.append(f("covered", "minor", "linked 120 households", "120 households"))
    s["consistency"].findings.append(f("contradicted", "none", "linked 120 households"))
    s["fluency"].findings.append(f("spelling", "minor", "an invented phrase"))
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("label 'waffle'" in p for p in problems)
    assert any("severity must be none" in p for p in problems)
    assert any("give it a severity" in p for p in problems)
    assert any("needs a source_quote" in p for p in problems)
    assert any("summary_quote is not in the summary" in p for p in problems)


def test_every_claim_must_be_classified(sample_dirs, rubric):
    r = good_report()
    s = scores_of(r, 0, 0)["consistency"]
    s.findings = s.findings[:-1]  # drop the claim about expansion
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("no finding covers the sentence \"Expansion to 300 households" in p for p in problems)


def test_relevance_needs_key_points(sample_dirs, rubric):
    r = good_report()
    s = scores_of(r, 1, 0)["relevance"]
    s.findings = [f("peripheral", "minor", "Eight weeks' written notice is required")]
    assert any("covered, under_emphasised, missing" in p for p in validate(r, ctx(sample_dirs, rubric)))


def test_skills_explain_every_label_and_boundary(rubric):
    for m in rubric.metrics:
        text = (ROOT / "skills" / m.skill / "SKILL.md").read_text(encoding="utf-8")
        for lb in m.scoring.labels:
            assert f"`{lb.name}`" in text, f"{m.skill} skill does not explain label {lb.name}"
        for rule in m.scoring.rules:
            assert rule.why in text, f"{m.skill} skill is missing the rule: {rule.why}"
        for boundary in m.scoring.boundaries.values():
            assert boundary in text
        assert "Worked example" in text


def test_report_shows_findings(sample_dirs, rubric):
    from rsi_eval.render import render_markdown

    md = render_markdown(good_report(), ctx(sample_dirs, rubric))
    assert '*contradicted, major*: "beat its production forecast"' in md


def test_instructions_carry_the_scoring_principles(rubric):
    from rsi_eval.instructions import build_instructions

    text = build_instructions(False, rubric=rubric)
    assert "Evidence first, score last" in text
    for principle in rubric.principles:
        assert principle in text
