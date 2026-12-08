"""Let the user choose which tools the agent has for a run.

When a run starts, the command line asks::

    0 = all tools, 1 = choose tools

With 1 it shows the tools that can be chosen, numbered, and reads the numbers
("1 2 3 4", "1/2", "4"). The agent then gets the chosen tools and the tools they
need; the others are not there for it to call. It still decides for itself when
and how to use what it has, and a report is written whatever was chosen.

Which tools can be chosen: every tool in ``tools/`` except the ones every run
needs (ALWAYS_ON) and the helpers that only serve another tool (NEEDS). A tool
added to ``tools/`` later can be chosen without a change here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

# Every run needs these: one finds the work, the other is where the agent thinks aloud.
ALWAYS_ON = frozenset({"find_evaluation_cases", "note"})
# Helpers that only serve one tool. They are on when that tool is chosen and off when it is not.
NEEDS = {"score_summary": ("open_evaluation_case", "allowed_score_range", "write_html_report")}
# The order of the list the user sees; any other tool comes after these.
ORDER = ("score_summary", "citation_precision", "citation_consistency", "semantic_judgment", "source_faithfulness")
SCORING_TOOL = "score_summary"  # without it a run does not score the summaries


@dataclass(frozen=True)
class ToolChoice:
    chosen: tuple[str, ...]  # the tools this run uses, of those that can be chosen
    not_chosen: tuple[str, ...]  # the ones the user left out
    skip: frozenset[str]  # every tool taken away from the agent: not chosen, and the helpers only they need

    @property
    def scoring(self) -> bool:
        """Whether this run scores the summaries on the rubric."""
        return SCORING_TOOL not in self.not_chosen


def choosable(tool_names: Iterable[str]) -> list[str]:
    """The tools a user can switch on or off, in the order they are listed."""
    helpers = {h for needs in NEEDS.values() for h in needs}
    can = [n for n in dict.fromkeys(tool_names) if n not in ALWAYS_ON and n not in helpers]
    return [n for n in ORDER if n in can] + [n for n in can if n not in ORDER]


def choose(tool_names: Iterable[str], chosen: Iterable[str] | None) -> ToolChoice:
    """The run's tools for what the user chose. ``chosen`` = None means all tools."""
    can = choosable(tool_names)
    wanted = None if chosen is None else set(chosen)
    picked = [n for n in can if wanted is None or n in wanted]
    left = [n for n in can if n not in picked]
    still_needed = {h for n in picked for h in NEEDS.get(n, ())}
    skip = set(left) | {h for n in left for h in NEEDS.get(n, ()) if h not in still_needed}
    return ToolChoice(tuple(picked), tuple(left), frozenset(skip))


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[\s,/;]+", text.strip()) if t]


def parse_numbers(text: str, count: int) -> list[int] | None:
    """The tool numbers a user typed, 1 to ``count``: "1 2 3 4", "1/2", "1,3" or "4".

    With fewer than ten tools the numbers may be typed without spaces ("1234"). None
    when the text is not an answer: empty, a number that is not in the list, or words.
    """
    out: list[int] = []
    for token in _tokens(text):
        if not token.isdigit():
            return None
        if 1 <= int(token) <= count:
            out.append(int(token))
        elif count <= 9 and all(1 <= int(d) <= count for d in token):
            out += [int(d) for d in token]
        else:
            return None
    return list(dict.fromkeys(out)) or None


def from_text(text: str, names: list[str]) -> list[str] | None:
    """The choice given on the command line (``--run-tools``): "all", or numbers and names of the
    tools in ``names``. Returns the chosen names, or None for all. Raises ValueError for anything else."""
    if text.strip().lower() in ("all", "0"):
        return None
    out: list[str] = []
    for token in _tokens(text):
        numbers = parse_numbers(token, len(names))
        if token in names:
            out.append(token)
        elif numbers:
            out += [names[n - 1] for n in numbers]
        else:
            raise ValueError(f"'{token}' is not a tool to run. Give numbers from 1 to {len(names)} or names "
                             f"({', '.join(names)}), or 'all'.")
    if not out:
        raise ValueError(f"no tool given. Give numbers from 1 to {len(names)}, names, or 'all'.")
    return list(dict.fromkeys(out))


def ask(tools: list[tuple[str, str]], read: Callable[[str], str] | None = None,
        say: Callable[[str], None] = print) -> list[str] | None:
    """Ask on the terminal which tools to run. ``tools`` is (name, what it does) in list order.

    Returns the chosen names, or None for all tools: the user typed 0, or nobody is
    there to answer (the question cannot be read).
    """
    read = read or input  # looked up now, not when this module was loaded
    try:
        while True:
            answer = read("Which tools do you want to run? 0 = all tools, 1 = choose tools: ").strip()
            if answer == "0":
                return None
            if answer == "1":
                break
            say("Type 0 or 1.")
        say("Tools you can choose:")
        for i, (name, what) in enumerate(tools, 1):
            say(f"  {i}. {name}: {what}")
        while True:
            numbers = parse_numbers(read("Numbers of the tools to run (for example 1 2 3 4, or 1/2, or 4): "),
                                    len(tools))
            if numbers:
                return [tools[n - 1][0] for n in numbers]
            say(f"Type one or more numbers from 1 to {len(tools)}.")
    except EOFError:
        return None
