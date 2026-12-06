"""Local mode: the same agent as a plain Agents SDK ``Agent``, for Windows.

No sandbox and no shell. The agent gets the same workspace in a temporary folder
and works on it through small, safe file tools that cannot leave that folder.
Skills are loaded with ``load_skill``; lessons from earlier runs come from
``lessons.jsonl`` and are shown in the instructions.

Nothing here imports ``agents.sandbox``, which needs Unix-only modules.
"""

from __future__ import annotations

import json
from pathlib import Path

from agents import FunctionTool, RunContextWrapper, function_tool

from .discovery import list_skills
from .self_check import EvalContext

MAX_READ_LINES = 400
MAX_LIST_ENTRIES = 500
LESSONS_SHOWN = 30


class WorkspaceError(ValueError):
    pass


def _root(ctx: RunContextWrapper[EvalContext]) -> Path:
    root = ctx.context.workspace_root
    if root is None:
        raise WorkspaceError("Workspace is not ready.")
    return root.resolve()


def _refusal(func):
    """Turn a WorkspaceError into a plain message the agent can read and act on."""
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except WorkspaceError as exc:
            return f"Refused: {exc}"

    return wrapper


def _inside(root: Path, rel: str) -> Path:
    target = (root / rel.strip().lstrip("/\\")).resolve()
    if target != root and root not in target.parents:
        raise WorkspaceError(f"'{rel}' is outside the workspace.")
    return target


@function_tool
@_refusal
def list_files(ctx: RunContextWrapper[EvalContext], path: str) -> str:
    """List the files under a folder of your workspace.

    Args:
        path: Folder relative to the workspace root, e.g. "inputs/text" or "." for everything.
    """
    root = _root(ctx)
    folder = _inside(root, path or ".")
    if not folder.is_dir():
        return f"Not a folder: {path}"
    entries = sorted(p.relative_to(root).as_posix() for p in folder.rglob("*") if p.is_file())
    more = len(entries) - MAX_LIST_ENTRIES
    listing = "\n".join(entries[:MAX_LIST_ENTRIES]) or "(empty)"
    return listing + (f"\n... and {more} more" if more > 0 else "")


@function_tool
@_refusal
def read_file(ctx: RunContextWrapper[EvalContext], path: str, start_line: int, max_lines: int) -> str:
    """Read lines from a text file in your workspace. Work through long files in parts.

    Args:
        path: File relative to the workspace root, e.g. "inputs/text/sources/report.pdf.txt".
        start_line: First line to read, counting from 1.
        max_lines: How many lines to read (at most 400).
    """
    target = _inside(_root(ctx), path)
    if not target.is_file():
        return f"No such file: {path}"
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(start_line, 1)
    count = min(max(max_lines, 1), MAX_READ_LINES)
    chunk = lines[start - 1 : start - 1 + count]
    end = start + len(chunk) - 1
    header = f"[{path}: lines {start}-{end} of {len(lines)}]"
    return header + "\n" + "\n".join(chunk)


@function_tool
@_refusal
def write_file(ctx: RunContextWrapper[EvalContext], path: str, content: str) -> str:
    """Write a text file under output/ in your workspace (e.g. a refined summary).

    Args:
        path: File path starting with "output/", e.g. "output/refined/report_Run3_summary.md".
        content: The full text to write.
    """
    root = _root(ctx)
    target = _inside(root, path)
    if (root / "output") not in target.parents:
        return "You can only write under output/."
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {target.relative_to(root).as_posix()} ({len(content)} characters)."


def make_load_skill(skills_dir: Path) -> FunctionTool:
    available = set(list_skills(skills_dir))

    @function_tool
    def load_skill(name: str) -> str:
        """Load the full instructions of one of your skills.

        Args:
            name: The skill's name, as listed in your instructions.
        """
        if name not in available:
            return f"No skill named '{name}'. Available: {', '.join(sorted(available)) or 'none'}."
        folder = skills_dir / name
        text = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        extras = sorted(
            p.relative_to(folder).as_posix() for p in folder.rglob("*")
            if p.is_file() and p.name != "SKILL.md"
        )
        if extras:
            text += "\n\n[Supporting files in this skill: " + ", ".join(extras) + "]"
        return text

    return load_skill


def recent_lessons(state_dir: Path, limit: int = LESSONS_SHOWN) -> list[str]:
    """The most recent distinct lessons recorded by earlier runs."""
    path = state_dir / "lessons.jsonl"
    if not path.is_file():
        return []
    seen: list[str] = []
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        # Skip untrusted runs: unreadable input, or a report that never passed the
        # self-check. Entries written before "trusted" existed are judged by "unresolved".
        if not entry.get("trusted", not entry.get("unresolved")):
            continue
        for lesson in entry.get("lessons", []):
            if lesson not in seen:
                seen.append(lesson)
            if len(seen) >= limit:
                return seen
    return seen


def local_tools(skills_dir: Path) -> list[FunctionTool]:
    tools = [list_files, read_file, write_file]
    if list_skills(skills_dir):
        tools.append(make_load_skill(skills_dir))
    return tools

