import re
from pathlib import Path

import pytest
from reports import METRICS, good_report, score

from rsi_eval.discovery import skill_index
from rsi_eval.instructions import build_instructions
from rsi_eval.inventory import build_inventory
from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.self_check import EvalContext, validate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


def test_rubric_has_the_four_sme_metrics(rubric):
    assert rubric.metric_names == ["coherence", "fluency", "relevance", "consistency"]
    for m in rubric.metrics:
        assert sorted(m.anchors) == ["1", "2", "3", "4", "5"]
        assert [a.label for a in m.anchors.values()] == [
            "Very poor", "Poor", "Adequate", "Good", "Very good"]
        assert m.steps
    assert {m.name for m in rubric.metrics if m.needs_source} == {"relevance", "consistency"}


def test_rubric_found_from_another_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_rubric(DEFAULT_RUBRIC) is not None
    assert load_rubric(tmp_path / "missing.json") is None


@pytest.mark.parametrize("scores, verdict", [
    ({"a": 4, "b": 5}, "pass"),
    ({"a": 3, "b": 5}, "needs_improvement"),
    ({"a": 2, "b": 5}, "fail"),
])
def test_verdict_rule(rubric, scores, verdict):
    assert rubric.verdict_for(scores) == verdict


def test_bands(rubric):
    assert [rubric.band_for(s) for s in range(1, 6)] == ["Poor", "Poor", "Fair", "Good", "Good"]


def test_each_metric_has_a_skill_that_matches_the_rubric(rubric):
    index = dict(skill_index(ROOT / "skills"))
    for m in rubric.metrics:
        text = (ROOT / "skills" / m.skill / "SKILL.md").read_text(encoding="utf-8")
        assert re.search(rf"^name: {m.skill}$", text, re.M)
        assert index[m.skill]
        assert m.criteria in text
        for anchor in m.anchors.values():
            assert anchor.description in text
        for step in m.steps:
            assert step in text
        assert "chain of thought" in text and "tree of thought" in text


def test_instructions_name_every_metric_and_skill(rubric):
    text = build_instructions(False, rubric=rubric)
    for m in rubric.metrics:
        assert f"`{m.name}`" in text and f"Skill: `{m.skill}`" in text
    assert "tree of thought" in text and "chain of thought" in text


def ctx(sample_dirs, rubric):
    return EvalContext(inventory=build_inventory(*sample_dirs), rubric=rubric)


def test_good_report_passes_with_rubric(sample_dirs, rubric):
    assert validate(good_report(), ctx(sample_dirs, rubric)) == []


def test_missing_and_extra_metrics(sample_dirs, rubric):
    r = good_report()
    run = r.evaluations[1].runs[0]
    run.scores = [s for s in run.scores if s.criterion != "fluency"] + [score("conciseness", 4)]
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("missing rubric metric(s): fluency" in p for p in problems)
    assert any("not in the rubric: conciseness" in p for p in problems)


def test_verdict_must_follow_rubric(sample_dirs, rubric):
    r = good_report()
    r.evaluations[0].runs[1].verdict = "needs_improvement"  # consistency is 2, so fail
    assert any("the rubric gives 'fail'" in p for p in validate(r, ctx(sample_dirs, rubric)))


def test_chain_and_tree_of_thought_are_required(sample_dirs, rubric):
    r = good_report()
    s = r.evaluations[1].runs[0].scores[0]
    s.reasoning = ["just a score"]
    s.candidates = s.candidates[:1]
    problems = validate(r, ctx(sample_dirs, rubric))
    assert any("reasoning step" in p for p in problems)
    assert any("distinct candidate score" in p for p in problems)

    r = good_report()
    s = r.evaluations[1].runs[0].scores[0]
    s.candidates = [c.model_copy(update={"score": 1}) for c in s.candidates] + [
        s.candidates[0].model_copy(update={"score": 2})]
    assert any("not one of the candidates" in p for p in validate(r, ctx(sample_dirs, rubric)))


def test_metric_names_are_case_insensitive(sample_dirs, rubric):
    r = good_report()
    for s in r.evaluations[1].runs[0].scores:
        s.criterion = s.criterion.upper()
    assert validate(r, ctx(sample_dirs, rubric)) == []


def test_helper_metrics_match_rubric(rubric):
    assert sorted(METRICS) == sorted(rubric.metric_names)
