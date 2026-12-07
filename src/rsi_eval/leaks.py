"""Code scan for instruction leaks and prompt leaks in a summary.

A leak is text the summary was never meant to show its reader: the template's
own instructions (an instruction leak) or the prompt and machinery behind it (a
prompt leak). Deciding that is a judgment, so the scoring model makes it, using
the ``leak_check`` skill. Code does the exact parts:

- it runs the rubric's ``leak_checks.patterns`` over the summary text, so common
  leaks are never missed;
- it checks each hit against the source, because text the source contains is
  never a leak (an interviewer reading out a form is not a leaked template).

The result goes to the scorers as leads, not verdicts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .cases import split_sentences
from .rubric import LeakChecks

_FIELD = re.compile(r"^[A-Z][\w'()/ -]{0,40}:\s*(?P<value>\S.*)$")


@dataclass(frozen=True)
class LeakSuspect:
    kind: str  # instruction_leak or prompt_leak
    phrase: str  # the words the pattern matched
    passage: str  # the sentence or field value that holds them
    why: str
    in_source: bool  # the source holds the same words, so this is not a leak

    @property
    def is_suspect(self) -> bool:
        return not self.in_source


def normalise(text: str) -> str:
    # Same normalisation the self-check uses for quotes, so both agree on "in the source".
    from .self_check import _normalise

    return _normalise(text)


@lru_cache(maxsize=64)
def _compile(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE | re.MULTILINE)


def _passage(text: str, start: int, end: int) -> str:
    """The sentence (or a field's value) around a match."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start: line_end if line_end >= 0 else len(text)]
    phrase = text[start:end]
    for sentence in split_sentences(line) or [line]:
        if phrase.strip() and normalise(phrase) in normalise(sentence):
            line = sentence
            break
    m = _FIELD.match(line.strip())
    if m and normalise(phrase) in normalise(m.group("value")):
        line = m.group("value")
    return line.strip()[:300]


def in_source(words: str, source_text: str | None) -> bool:
    """True if the source holds these words (after the same normalisation as quote checks)."""
    if not source_text:
        return False
    w = normalise(words).strip(" .\"'")
    return bool(w) and w in normalise(source_text)


def scan(summary_text: str, source_text: str | None, leaks: LeakChecks | None) -> list[LeakSuspect]:
    """Every pattern hit in the summary, once per (kind, passage), marked if the source holds it."""
    if leaks is None or not summary_text:
        return []
    found: dict[tuple[str, str], LeakSuspect] = {}
    for p in leaks.patterns:
        for m in _compile(p.pattern).finditer(summary_text):
            phrase = m.group(0).strip()
            if not phrase:
                continue
            passage = _passage(summary_text, m.start(), m.end())
            key = (p.kind, normalise(passage))
            if key in found:
                continue
            # Either the matched words or the whole passage in the source means the source says it.
            src = in_source(phrase, source_text) or in_source(passage, source_text)
            found[key] = LeakSuspect(p.kind, phrase, passage, p.why, src)
    return list(found.values())


def describe(suspects: list[LeakSuspect], kinds: set[str] | None = None) -> str:
    """The scan as the scorers read it."""
    chosen = [s for s in suspects if kinds is None or s.kind in kinds]
    lines = [("Leak scan (code: pattern hits, each checked against the source). These are leads, "
              "not verdicts: confirm each in context, and look for leaks no pattern catches.")]
    leads = [s for s in chosen if s.is_suspect]
    alikes = [s for s in chosen if not s.is_suspect]
    if not chosen:
        lines.append("- No pattern hits.")
    for s in leads:
        lines.append(f"- Suspect {s.kind}: \"{s.phrase}\" in \"{s.passage}\" ({s.why}). Not in the source.")
    for s in alikes:
        lines.append(f"- Look-alike, NOT a leak: \"{s.phrase}\" in \"{s.passage}\" ({s.why}). "
                     "The source holds these words.")
    return "\n".join(lines)
