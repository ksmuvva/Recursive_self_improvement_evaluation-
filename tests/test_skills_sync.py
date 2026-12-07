"""The skills in skills/ are generated from the rubric; this keeps them in step.

If this fails, run:  uv run python scripts/build_skills.py
"""

from pathlib import Path

from rsi_eval.discovery import list_skills
from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.skill_builder import GUIDANCE, build_skills, load_guidance

ROOT = Path(__file__).resolve().parents[1]


def test_committed_skills_match_the_generator():
    built = build_skills(load_rubric(ROOT / DEFAULT_RUBRIC), load_guidance(ROOT / GUIDANCE))
    for name, text in built.items():
        committed = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert committed == text, f"skills/{name}/SKILL.md is out of date: run scripts/build_skills.py"


def test_every_skill_comes_from_the_rubric():
    built = build_skills(load_rubric(ROOT / DEFAULT_RUBRIC), load_guidance(ROOT / GUIDANCE))
    assert sorted(built) == list_skills(ROOT / "skills")


def test_leak_skill_has_both_kinds_and_reasoning():
    text = (ROOT / "skills" / "leak_check" / "SKILL.md").read_text(encoding="utf-8")
    for needle in ("`instruction_leak`, scored under fluency", "`prompt_leak`, scored under relevance",
                   "Judged against the source", "chain of thought", "tree of thought",
                   "Unknown and briefly note what was missing"):
        assert needle in text
