"""Exact, repeatable analysis of evaluation cases ("program of thought").

A *case* is one source document with all of its summaries (Run1, Run2, ...).
Everything here is computed by code, never by a model, so it gives the same
answer every time: which summaries belong to which source, numbered sentences,
which source sentences each summary sentence most resembles, which numbers in a
summary do not appear in its source, how two runs differ, and which scores a set
of findings allows under the rubric.

These are *hints and measurements*, not judgements. The agent still decides what
a summary gets right or wrong, using the metric skills; the tools in
``tools/evaluation_cases.py`` hand these results to it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .inventory import Inventory

# --- text basics ----------------------------------------------------------------------

_STOP = set(
    "a an the and or but if of to in on at by for with from as is are was were be been being "
    "it its this that these those there their they them he she his her we our you your i "
    "not no so than then also about into over under after before up down out more most less "
    "very can could will would should may might must has have had do does did which who whom "
    "what when where why how all any each both such only own same other some per via".split()
)

_NUMBER_WORDS = {
    w: str(i) for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split())
} | {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
     "eighty": "80", "ninety": "90", "hundred": "100", "thousand": "1000"}

_WORD_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*%?")
_NUM_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*(%|percent\b|per cent\b)?", re.I)


def words(text: str) -> list[str]:
    return text.split()


def _stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(token) > len(suffix) + 2 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def content_tokens(text: str) -> set[str]:
    """Lower-cased content words (stop words dropped, number words as digits, light stemming)."""
    out = set()
    for tok in _WORD_RE.findall(text.lower().replace("’", "'")):
        tok = _NUMBER_WORDS.get(tok, tok)
        if tok in _STOP or len(tok) < 2 and not tok.isdigit():
            continue
        out.add(_stem(tok.replace(",", "")))
    return out


def numbers(text: str) -> list[str]:
    """Numbers in a text, normalised: '1,200' -> '1200', '8 percent' -> '8%', 'eight' -> '8'."""
    found = []
    for m in _NUM_RE.finditer(text):
        value = m.group(1).replace(",", "") + (f".{m.group(2)}" if m.group(2) else "")
        found.append(value + ("%" if m.group(3) else ""))
    for tok in re.findall(r"[a-z]+", text.lower()):
        if tok in _NUMBER_WORDS and tok not in ("zero", "one"):  # "one" is usually not a quantity
            found.append(_NUMBER_WORDS[tok])
    return found


def _bare(number: str) -> str:
    return number.rstrip("%")


# Where one unit ends: a blank line, a list item, a heading, or a new line that starts a
# "Label: value" field (structured JSON renders that way). A plain line break inside a
# paragraph (hard-wrapped PDF text) is not a boundary.
_BLOCK_BREAK = re.compile(
    r"\n\s*\n|\n\s*(?:[-*•]|\d+[.)])\s+|\n(?=#)|\n(?=[A-Z][\w'()/ -]{0,40}:\s)"
)
# A sentence ends at . ! ? or at a closing citation bracket such as "[AIR Question 36-40]",
# also when a closing quote or bracket follows the stop: ...ran away.” The next sentence.
_SENTENCE_BREAK = re.compile(r"(?:(?<=[.!?\]])|(?<=[.!?][\"'”’)]))\s+(?=[A-Z0-9\"'(“‘])")


def split_sentences(text: str) -> list[str]:
    """Sentences, list items and labelled fields, in order. Headings and short fragments are kept."""
    out = []
    for block in _BLOCK_BREAK.split(text or ""):
        for s in _SENTENCE_BREAK.split(block):
            s = re.sub(r"\s+", " ", s).strip().lstrip("#-*• ").strip()
            if s:
                out.append(s)
    return out


_FIELD = re.compile(r"^[A-Z][\w'()/ -]{0,40}:\s*(?P<value>\S.*)$")
MAX_FIELD_WORDS = 6


def is_metadata_field(unit: str) -> bool:
    """A short "Label: value" record such as "Interview id: Synth2026" or "Age: 28".

    Ids, names, dates and file names are record-keeping, not statements about what
    the source says, so they need no consistency finding of their own. A field that
    holds a sentence ("Summary: The Applicant said ...") or a citation is a claim.
    """
    m = _FIELD.match(unit.strip())
    if not m:
        return False
    value = m.group("value")
    return len(value.split()) <= MAX_FIELD_WORDS and "[" not in value and not re.search(r"[.!?]\s+\S", value)


def coverage(part: set[str], whole: set[str]) -> float:
    """Share of ``part``'s content words that also occur in ``whole``."""
    return len(part & whole) / len(part) if part else 0.0


def dice(a: set[str], b: set[str]) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a or b else 1.0


# --- tool 1a: identify the cases -------------------------------------------------------

MISMATCH_MARGIN = 0.15  # another source fits a summary's content this much better: warn
UNMATCHED_SUGGEST = 0.5  # an unmatched summary fits a source this well: suggest it


@dataclass
class RunInfo:
    summary_file: str
    run: int | None
    words: int
    compression: float | None  # summary words / source words
    content_fit: float  # share of the summary's content words found in its source
    readable: bool


@dataclass
class Case:
    source_file: str
    source_words: int
    readable: bool
    runs: list[RunInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class CaseList:
    cases: list[Case]
    unmatched_summaries: list[dict]
    skipped_files: list[str]
    warnings: list[str]


def find_cases(inv: Inventory) -> CaseList:
    """Every source with its summaries ordered by run, checked by file name *and* by content."""
    src_tokens = {s.rel: content_tokens(s.text or "") for s in inv.sources}
    src_words = {s.rel: len(words(s.text or "")) for s in inv.sources}
    by_rel = {s.rel: s for s in inv.summaries}
    cases, global_warnings = [], []

    for src in inv.sources:
        case = Case(source_file=src.rel, source_words=src_words[src.rel], readable=not src.error)
        if src.rel in inv.unreadable_sources:
            case.readable = False
            case.warnings.append(f"SOURCE LOOKS UNREADABLE: {inv.unreadable_sources[src.rel]}. "
                                 "Do not score its summaries; say so in your report.")
        for rel in inv.suggested_pairs.get(src.rel, []):
            summ = by_rel[rel]
            toks = content_tokens(summ.text or "")
            fit = coverage(toks, src_tokens[src.rel])
            n = len(words(summ.text or ""))
            case.runs.append(RunInfo(
                summary_file=rel, run=summ.run, words=n,
                compression=round(n / src_words[src.rel], 3) if src_words[src.rel] else None,
                content_fit=round(fit, 2), readable=not summ.error,
            ))
            if summ.error:
                case.warnings.append(f"{rel} could not be read ({summ.error}).")
            elif n == 0:
                case.warnings.append(f"{rel} is empty.")
            elif src_words[src.rel] and n > src_words[src.rel]:
                case.warnings.append(f"{rel} is longer than its source ({n} vs {src_words[src.rel]} words).")
            better = _best_by_content(toks, src_tokens, exclude=src.rel)
            if toks and better and better[1] - fit >= MISMATCH_MARGIN:
                case.warnings.append(
                    f"{rel} is paired with this source by its file name, but its content fits "
                    f"'{better[0]}' better ({better[1]:.2f} vs {fit:.2f}). Check the pairing."
                )
        case.warnings += _run_number_warnings(case)
        if not case.runs:
            case.warnings.append("No summary is paired with this source.")
        cases.append(case)

    unmatched = []
    for rel in inv.unmatched_summaries:
        toks = content_tokens(by_rel[rel].text or "")
        best = _best_by_content(toks, src_tokens)
        entry = {"summary_file": rel, "run": by_rel[rel].run, "suggested_source": None, "content_fit": None}
        if best and best[1] >= UNMATCHED_SUGGEST:
            entry["suggested_source"], entry["content_fit"] = best[0], round(best[1], 2)
        unmatched.append(entry)
    if inv.skipped:
        global_warnings.append(f"{len(inv.skipped)} file(s) skipped as unsupported formats.")
    return CaseList(cases=cases, unmatched_summaries=unmatched, skipped_files=list(inv.skipped),
                    warnings=global_warnings)


def _best_by_content(toks: set[str], src_tokens: dict[str, set[str]], exclude: str | None = None):
    scored = [(rel, coverage(toks, t)) for rel, t in src_tokens.items() if rel != exclude]
    return max(scored, key=lambda x: x[1]) if scored else None


def _run_number_warnings(case: Case) -> list[str]:
    out = []
    runs = [r.run for r in case.runs if r.run is not None]
    dupes = sorted({r for r in runs if runs.count(r) > 1})
    if dupes:
        out.append(f"Run number(s) used more than once: {', '.join(map(str, dupes))}.")
    if runs:
        gaps = sorted(set(range(min(runs), max(runs) + 1)) - set(runs))
        if gaps:
            out.append(f"Run number(s) missing in the sequence: {', '.join(map(str, gaps))}.")
    unnumbered = [r.summary_file for r in case.runs if r.run is None]
    if unnumbered and len(case.runs) > 1:
        out.append(f"No run number in the name of: {', '.join(unnumbered)}.")
    return out


# --- tool 1b: open a case --------------------------------------------------------------

ALIGN_MIN = 0.2  # weakest resemblance worth showing
LOW_SUPPORT = 0.35  # summary sentence whose best match is below this: flag it
RUN_MATCH = 0.5  # two run sentences at least this similar say the same thing


@dataclass
class Alignment:
    sentence_id: str
    text: str
    best_source: list[tuple[str, float]]  # (source sentence id, coverage)
    numbers_not_in_source: list[str]
    low_support: bool


@dataclass
class RunDiff:
    run_a: str
    run_b: str
    similarity: float  # Dice over content words, 0 to 1
    matched: list[tuple[str, str, float]]  # (A id, B id, similarity)
    only_in_a: list[str]  # sentence ids
    only_in_b: list[str]
    numbers_only_in_a: list[str]
    numbers_only_in_b: list[str]


@dataclass
class CaseView:
    source_file: str
    source_sentences: list[tuple[str, str]]
    summaries: dict[str, list[Alignment]]
    stats: dict[str, dict]
    run_diffs: list[RunDiff]


def open_case(source_text: str, summaries: dict[str, str]) -> CaseView:
    """Number every sentence, align each summary sentence to the source, and diff the runs."""
    src_sents = split_sentences(source_text)
    src_ids = [f"S{i}" for i in range(1, len(src_sents) + 1)]
    src_toks = [content_tokens(s) for s in src_sents]
    src_numbers = {_bare(n) for n in numbers(source_text)}
    src_all = content_tokens(source_text)
    src_words = len(words(source_text))

    view = CaseView(source_file="", source_sentences=list(zip(src_ids, src_sents)),
                    summaries={}, stats={}, run_diffs=[])
    letters = _run_letters(len(summaries))
    sent_cache: dict[str, list[tuple[str, str, set[str]]]] = {}
    for letter, (name, text) in zip(letters, summaries.items()):
        rows, sents = [], split_sentences(text)
        sent_cache[name] = []
        for j, sent in enumerate(sents, 1):
            sid, toks = f"{letter}{j}", content_tokens(sent)
            sent_cache[name].append((sid, sent, toks))
            ranked = sorted(((src_ids[k], coverage(toks, src_toks[k])) for k in range(len(src_sents))),
                            key=lambda x: -x[1])
            best = [(i, round(c, 2)) for i, c in ranked[:2] if c >= ALIGN_MIN]
            missing = [n for n in numbers(sent) if _bare(n) not in src_numbers]
            rows.append(Alignment(sentence_id=sid, text=sent, best_source=best,
                                  numbers_not_in_source=missing,
                                  low_support=bool(toks) and (not best or best[0][1] < LOW_SUPPORT)))
        view.summaries[name] = rows
        n = len(words(text))
        view.stats[name] = {
            "words": n,
            "sentences": len(sents),
            "compression": round(n / src_words, 3) if src_words else None,
            "content_fit": round(coverage(content_tokens(text), src_all), 2),
            "numbers_not_in_source": sum(len(r.numbers_not_in_source) for r in rows),
            "low_support_sentences": sum(r.low_support for r in rows),
        }

    names = list(summaries)
    for i in range(len(names)):
        for k in range(i + 1, len(names)):
            view.run_diffs.append(_diff(names[i], summaries[names[i]], sent_cache[names[i]],
                                        names[k], summaries[names[k]], sent_cache[names[k]]))
    return view


def _run_letters(n: int) -> list[str]:
    return [chr(ord("A") + i) if i < 26 else f"R{i + 1}." for i in range(n)]


def _diff(a, a_text, a_sents, b, b_text, b_sents) -> RunDiff:
    pairs = sorted(((dice(ta, tb), ia, ib) for ia, _, ta in a_sents for ib, _, tb in b_sents),
                   key=lambda x: -x[0])
    used_a, used_b, matched = set(), set(), []
    for sim, ia, ib in pairs:  # greedy one-to-one matching, most similar first
        if sim < RUN_MATCH:
            break
        if ia not in used_a and ib not in used_b:
            used_a.add(ia), used_b.add(ib), matched.append((ia, ib, round(sim, 2)))
    na, nb = {_bare(n) for n in numbers(a_text)}, {_bare(n) for n in numbers(b_text)}
    return RunDiff(
        run_a=a, run_b=b,
        similarity=round(dice(content_tokens(a_text), content_tokens(b_text)), 2),
        matched=sorted(matched),
        only_in_a=[i for i, _, _ in a_sents if i not in used_a],
        only_in_b=[i for i, _, _ in b_sents if i not in used_b],
        numbers_only_in_a=sorted(na - nb), numbers_only_in_b=sorted(nb - na),
    )


def load_summary_text(inv: Inventory, name: str, workspace_root: Path | None) -> str | None:
    """Text of an input summary, or of a refined one written to output/refined/."""
    if name.startswith("refined/") and workspace_root is not None:
        path = workspace_root / "output" / name
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    return inv.summary_text(name)
