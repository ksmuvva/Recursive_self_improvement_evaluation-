"""Find the tools and skills the agent can use.

Tools: every ``*.py`` file in the tools folder (default ``./tools``) is imported,
and every Agents SDK tool defined at module level is given to the agent, e.g.::

    # tools/word_count.py
    from agents import function_tool

    @function_tool
    def word_count(text: str) -> int:
        \"\"\"Count the words in a text.\"\"\"
        return len(text.split())

A module can instead define ``TOOLS = [...]`` to choose exactly what it exports.
Files whose names start with ``_`` are ignored.

Skills: every sub-folder of the skills folder (default ``./skills``) that holds a
``SKILL.md`` is offered to the agent. The agent sees the skill index (name and
description) and loads a skill only when it decides to use it: in sandbox mode
through the SDK's Skills capability, in local mode through the ``load_skill`` tool.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from typing import TYPE_CHECKING

from agents import FunctionTool, Tool

if TYPE_CHECKING:  # sandbox imports stay lazy so local mode never needs them
    from agents.sandbox.capabilities import Skills

# Tool classes the SDK can run on the host. Hosted tools (web search etc.) also count.
_TOOL_TYPES: tuple[type, ...] = tuple(
    t for t in getattr(Tool, "__args__", ()) if isinstance(t, type)
) or (FunctionTool,)


class ToolLoadError(RuntimeError):
    pass


def load_tools(tools_dir: Path) -> list[Tool]:
    if not tools_dir.is_dir():
        return []
    tools: list[Tool] = []
    seen: set[str] = set()
    for path in sorted(tools_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = _import_file(path)
        exported = getattr(module, "TOOLS", None)
        candidates = list(exported) if exported is not None else list(vars(module).values())
        for obj in candidates:
            if isinstance(obj, _TOOL_TYPES):
                name = getattr(obj, "name", repr(obj))
                if name in seen:
                    raise ToolLoadError(f"Two tools are named '{name}' (second one in {path.name}).")
                seen.add(name)
                tools.append(obj)
    return tools


def _import_file(path: Path):
    module_name = f"rsi_eval_user_tools.{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ToolLoadError(f"Cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise ToolLoadError(f"Failed to load tool file {path.name}: {exc}") from exc
    return module


def list_skills(skills_dir: Path) -> list[str]:
    if not skills_dir.is_dir():
        return []
    return sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))


def skill_index(skills_dir: Path) -> list[tuple[str, str]]:
    """(name, description) for each skill, read from SKILL.md front matter."""
    index = []
    for name in list_skills(skills_dir):
        text = (skills_dir / name / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        description = ""
        if text.startswith("---"):
            front = text.split("---", 2)[1] if text.count("---") >= 2 else ""
            for line in front.splitlines():
                if line.strip().lower().startswith("description:"):
                    description = line.split(":", 1)[1].strip().strip("\"'")
        index.append((name, description))
    return index


def skills_capability(skills_dir: Path) -> Skills | None:
    """Return the SDK Skills capability for the skills folder, or None when it is empty.

    Skills are passed in as content rather than as a mounted folder, so the skills
    folder can live anywhere (the SDK only mounts local folders under the working
    folder).
    """
    from agents.sandbox.capabilities import Skill, Skills
    from agents.sandbox.entries import File

    skills = []
    for name, description in skill_index(skills_dir):
        folder = skills_dir / name
        references = {
            p.relative_to(folder).as_posix(): File(content=p.read_bytes())
            for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != "SKILL.md"
        }
        skills.append(
            Skill(
                name=name,
                description=description or name,
                content=(folder / "SKILL.md").read_text(encoding="utf-8"),
                references=references,
            )
        )
    return Skills(skills=skills) if skills else None
