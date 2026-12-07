"""Write skills/*/SKILL.md from rubric/sme_metrics.json and rubric/skill_guidance.json.

    uv run python scripts/build_skills.py           # write the skills
    uv run python scripts/build_skills.py --check   # exit 1 if any skill is out of date
"""

from __future__ import annotations

import sys
from pathlib import Path

from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.skill_builder import GUIDANCE, build_skills, load_guidance, write_skills

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    rubric = load_rubric(ROOT / DEFAULT_RUBRIC)
    guidance = load_guidance(ROOT / GUIDANCE)
    skills_dir = ROOT / "skills"
    if "--check" in argv:
        stale = [name for name, text in build_skills(rubric, guidance).items()
                 if not (skills_dir / name / "SKILL.md").is_file()
                 or (skills_dir / name / "SKILL.md").read_text(encoding="utf-8") != text]
        for name in stale:
            print(f"out of date: skills/{name}/SKILL.md")
        return 1 if stale else 0
    for path in write_skills(rubric, guidance, skills_dir):
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
