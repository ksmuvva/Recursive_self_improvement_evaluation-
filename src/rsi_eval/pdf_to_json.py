"""Convert PDF inputs to JSON, so evaluations compare clean text instead of PDF pages.

A PDF only stores text placed on pages, so plain extraction leaves page breaks in
the middle of sentences, splits citations such as "[AIR Question 67-" / "76]" and
keeps repeated page headers and footers. Here the pages are joined back up first:

- a line that repeats on most pages (a header or footer) or reads "Page n of m"
  is dropped;
- a page that ends mid-sentence continues on the next page as the same paragraph.

Two kinds of PDF are recognised:

- **Interview transcript** (``QUESTION n`` ... ``ANSWER`` ... blocks): written as
  structured JSON with an ``interview_questions`` list of ``number`` /
  ``question`` / ``answer`` items and the record's sections, the same shape as
  the transcript JSON the PDF was printed from. Citations such as
  "[AIR Question 53]" and "[AIR Claimant ID]" then find their part of the source.
- **Anything else** (a summary): written as ``{"source_pdf": ..., "text": ...}``
  with the joined-up text.

Run it on its own with ``pdf_to_json <file or folder> [--out folder]``;
``process_summary`` runs it on ``User_input`` before evaluating.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

PAGE_NUMBER = re.compile(r"^\s*(?:.*\bPage\s+\d+\s+of\s+\d+.*|Page\s+\d+|\d+\s*/\s*\d+|-\s*\d+\s*-)\s*$", re.I)
# A page whose text ends like this has finished its sentence; otherwise it runs on.
SENTENCE_END = re.compile(r"[.!?:;\])\"'”’]\s*$")
REPEAT_SHARE = 0.5  # a line on at least this share of pages (and 3 or more) is a header/footer
EDGE_LINES = 2  # headers and footers are only looked for in the first and last lines of a page

# --- pages to text ----------------------------------------------------------------------


def pdf_pages(path: Path) -> list[str]:
    from pypdf import PdfReader

    return [page.extract_text() or "" for page in PdfReader(str(path)).pages]


def _edges(lines: list[str]) -> set[str]:
    return set(lines[:EDGE_LINES] + lines[-EDGE_LINES:])


def _repeated_lines(pages: list[list[str]]) -> set[str]:
    """Lines at the top or bottom of most pages: running headers and footers."""
    if len(pages) < 3:
        return set()
    seen = Counter(line for lines in pages for line in _edges(lines))
    return {line for line, n in seen.items()
            if n >= max(3, REPEAT_SHARE * len(pages)) and not (QUESTION_LINE.match(line) or ANSWER_LINE.match(line))}


def join_pages(pages: list[str]) -> str:
    """The pages as one text: headers, footers and page numbers out, broken sentences rejoined."""
    page_lines = [[ln.strip() for ln in page.splitlines() if ln.strip()] for page in pages]
    repeated = _repeated_lines(page_lines)
    text = ""
    for all_lines in page_lines:
        edges = _edges(all_lines)
        lines = [ln for ln in all_lines
                 if not (ln in edges and (ln in repeated or PAGE_NUMBER.match(ln)))]
        body = "\n".join(lines).strip()
        if not body:
            continue
        if not text:
            text = body
        elif SENTENCE_END.search(text):
            text += "\n\n" + body  # the page ended cleanly: a new paragraph
        else:
            text += "\n" + body  # mid-sentence: the same paragraph carries on
    return text


def pdf_text(path: Path) -> str:
    return join_pages(pdf_pages(path))


# --- interview transcript ------------------------------------------------------------------

QUESTION_LINE = re.compile(r"^QUESTION\s+(\d+)\s*$")
ANSWER_LINE = re.compile(r"^ANSWER\s*$")

# Section headings of the transcript layout, mapped to the keys of the transcript JSON.
# "attendees_id_checks" is the key the citation settings look for ("[AIR Claimant ID]").
SECTIONS = {
    "Claimant details": "claimant_details",
    "Interview arrangements": "interview_details",
    "Attendees and identification checks": "attendees_id_checks",
    "Immigration adviser": "immigration_adviser",
    "Interview checks": "interview_checks",
    "Documents and evidence": "documents_and_evidence",
    "Interview conclusion": "interview_conclusion",
    "Concluding questions": "concluding_questions",
    "Outstanding evidence": "outstanding_evidence",
    "Final comments": "final_comments",
    "Source and record metadata": "source_metadata",
    "Past interview records": "past_interviews",
}
QUESTIONS_HEADING = "Interview questions and answers"


def is_transcript(text: str) -> bool:
    lines = [ln.strip() for ln in text.splitlines()]
    return sum(bool(QUESTION_LINE.match(ln)) for ln in lines) >= 2 and any(ANSWER_LINE.match(ln) for ln in lines)


def _sections(lines: list[str]) -> tuple[list[str], dict[str, dict]]:
    """Lines before the first known heading (the preamble), and each section as {"details": its lines}.

    A section is an object, not a string, so it is rendered under its own heading
    (e.g. "## Attendees id checks"), the way the transcript JSON renders.
    """
    preamble, sections, current = [], {}, None
    for line in lines:
        key = SECTIONS.get(line.strip())
        if key:
            current = key
            sections.setdefault(current, [])
        elif current is None:
            preamble.append(line)
        else:
            sections[current].append(line)
    return preamble, {k: {"details": "\n".join(v).strip()} for k, v in sections.items() if "\n".join(v).strip()}


def _join(lines: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def transcript_record(text: str, name: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first_q = next(i for i, ln in enumerate(lines) if QUESTION_LINE.match(ln))
    before = lines[:first_q]
    if QUESTIONS_HEADING in before:  # the heading and its note belong to no section
        before = before[:before.index(QUESTIONS_HEADING)]

    questions, after, i = [], [], first_q
    while i < len(lines):
        m = QUESTION_LINE.match(lines[i])
        if not m:
            break
        j = i + 1
        q_lines, a_lines = [], []
        while j < len(lines) and not ANSWER_LINE.match(lines[j]) and not QUESTION_LINE.match(lines[j]):
            q_lines.append(lines[j])
            j += 1
        if j < len(lines) and ANSWER_LINE.match(lines[j]):
            j += 1
            while j < len(lines) and not QUESTION_LINE.match(lines[j]) and lines[j] not in SECTIONS:
                a_lines.append(lines[j])
                j += 1
        questions.append({"number": m.group(1), "question": _join(q_lines), "answer": _join(a_lines)})
        i = j
    after = lines[i:]

    preamble, sections = _sections(before)
    _, end_sections = _sections(after)
    record: dict = {"source_pdf": name, "converted_from": "pdf"}
    if preamble:
        record["record_overview"] = "\n".join(preamble)
    data = dict(sections)
    data["interview_questions"] = questions
    data.update(end_sections)
    record["acsInterviewData"] = data
    return record


# --- any PDF ---------------------------------------------------------------------------------


def pdf_to_record(path: Path) -> dict:
    """The JSON record for one PDF: a structured transcript, or the joined-up text."""
    text = pdf_text(path)
    if is_transcript(text):
        return transcript_record(text, path.name)
    return {"source_pdf": path.name, "converted_from": "pdf", "text": text}


def convert_file(path: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (path.stem + ".json")
    out.write_text(json.dumps(pdf_to_record(path), indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def convert_folder(folder: Path, out_dir: Path) -> list[tuple[Path, Path]]:
    """Every PDF in ``folder`` as JSON in ``out_dir`` (same sub-folders); other files are copied as they are.

    ``out_dir`` is emptied first, so files removed from ``folder`` do not linger.
    Returns (input, output) pairs.
    """
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    done = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")):
        target_dir = out_dir / path.parent.relative_to(folder)
        if path.suffix.lower() == ".pdf":
            done.append((path, convert_file(path, target_dir)))
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            done.append((path, Path(shutil.copy2(path, target_dir / path.name))))
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pdf_to_json", description="Convert PDF files to JSON for evaluation.")
    parser.add_argument("input", type=Path, help="A PDF file or a folder of files")
    parser.add_argument("--out", type=Path, default=None,
                        help="Output folder (default: next to a file; <folder>_json for a folder)")
    args = parser.parse_args(argv)
    if args.input.is_dir():
        out = args.out or args.input.with_name(args.input.name + "_json")
        pairs = convert_folder(args.input, out)
    elif args.input.is_file():
        pairs = [(args.input, convert_file(args.input, args.out or args.input.parent))]
    else:
        print(f"Not found: {args.input}", file=sys.stderr)
        return 1
    for src, dst in pairs:
        kind = "converted" if src.suffix.lower() == ".pdf" else "copied"
        print(f"{kind}: {src} -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
