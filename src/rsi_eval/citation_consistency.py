"""Citation consistency: when one source has several summary runs, do the runs cite the same way?

The runs are compared only with each other, never with the source. A model does
the comparison (one chat-model call answering in a strict JSON schema, high reasoning effort): it lines the runs up
statement by statement, reads each run's citation for that statement, and
judges whether they agree in meaning, not only in their numbers ("Question
36-40" and "Question 36-39" point to the same evidence; "Question 41" and
"Question 90" for the same statement do not).

Code only does the plumbing: it numbers each run's lines so the model can refer
to them, puts the exact text back into the table from those line numbers, lists
any line the model did not place, counts the model's verdicts, and renders a
spreadsheet-style table (a Word document) named after the runs, e.g.
``citation_consistency_<source>_run1_run2.docx``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from .cases import is_metadata_field, split_sentences
from .citation_judge import ask_json

RowVerdict = Literal["consistent", "partly_consistent", "inconsistent", "only_in_some_runs", "uncited"]
VERDICT_LABEL = {"consistent": "Consistent", "partly_consistent": "Partly consistent",
                 "inconsistent": "Inconsistent", "only_in_some_runs": "Only in some runs",
                 "uncited": "No citation in any run", "not_placed": "Not placed by the model"}
VERDICT_CLASS = {"consistent": "good", "partly_consistent": "fair", "inconsistent": "poor",
                 "only_in_some_runs": "fair", "uncited": "", "not_placed": "poor"}


# --- what the model sees and returns -------------------------------------------------


@dataclass
class RunText:
    label: str  # "Run1"
    summary_file: str
    lines: list[tuple[str, str]]  # (line id, text), e.g. ("Run1-L3", "The Applicant said ... [AIR Question 41]")


def number_lines(label: str, summary_file: str, text: str) -> RunText:
    """Each statement of a run with an id the model can point to. Short metadata fields are left out."""
    lines = [s for s in split_sentences(text) if len(s.split()) >= 3 and not is_metadata_field(s)]
    return RunText(label, summary_file, [(f"{label}-L{i}", s) for i, s in enumerate(lines, 1)])


class RunCell(BaseModel):
    run: str = Field(description="Run label, e.g. Run1")
    line_ids: list[str] = Field(description="Ids of this run's lines that make the statement; empty if it is absent")
    citations: str = Field(description="This run's citation(s) for the statement as written, or empty")


class ConsistencyRow(BaseModel):
    statement: str = Field(description="The statement in a few words, as the runs share it")
    cells: list[RunCell] = Field(description="One cell per run, in run order")
    verdict: RowVerdict
    difference: str = Field(description="How the runs' citations differ and whether that matters; empty if they agree")


CONSISTENCY_RULES = """Compare how several summary runs of the same source cite their statements.

The runs were produced from the same source, so they should make the same
statements and cite the same evidence. You see only the runs, not the
source: judge the runs against each other.

1. Line the runs up statement by statement. A statement may be worded
   differently, split over two lines, or merged into one line in another run;
   match on meaning. Put every line of every run in exactly one row.
2. For each row, read each run's citation and decide whether the runs cite
   the same evidence. Judge meaning, not exact numbers: an overlapping range
   that covers the same answers ("36-40" vs "36-39") can be consistent;
   citing different questions for the same statement is not.
3. Give each row a verdict:
   - consistent: every run makes the statement and cites the same evidence;
   - partly_consistent: the runs' citations overlap but one is wider,
     narrower or adds or drops a reference that may matter;
   - inconsistent: the runs cite different evidence for the same statement;
   - only_in_some_runs: at least one run does not make the statement at all;
   - uncited: the runs make the statement but none cites anything.
4. Then say overall how consistent the runs' citations are, and how different
   the runs are in what they say."""

_STRINGS = {"type": "array", "items": {"type": "string"}}
CONSISTENCY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["reasoning", "rows", "overall", "how_different"],
    "properties": {
        "reasoning": {"type": "string", "description":
                      "Step by step: how you matched the statements and judged each citation difference"},
        "rows": {"type": "array", "description": "One row per statement, in the order of the first run", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["statement", "cells", "verdict", "difference"],
            "properties": {
                "statement": {"type": "string", "description": "The statement in a few words, as the runs share it"},
                "cells": {"type": "array", "description": "One cell per run, in run order", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["run", "line_ids", "citations"],
                    "properties": {
                        "run": {"type": "string", "description": "Run label, e.g. Run1"},
                        "line_ids": {**_STRINGS, "description":
                                     "Ids of this run's lines that make the statement; empty if it is absent"},
                        "citations": {"type": "string",
                                      "description": "This run's citation(s) for the statement as written, or empty"},
                    }}},
                "verdict": {"type": "string", "enum": list(RowVerdict.__args__)},
                "difference": {"type": "string", "description":
                               "How the runs' citations differ and whether that matters; empty if they agree"},
            }}},
        "overall": {"type": "string",
                    "description": "Two or three sentences: how consistent the citations are across runs"},
        "how_different": {"type": "string",
                          "description": "Two or three sentences: how different the runs are in content"},
    },
}


def consistency_prompt(runs: list[RunText]) -> str:
    payload = {r.label: [{"id": i, "text": t} for i, t in r.lines] for r in runs}
    return (f"{CONSISTENCY_RULES}\n\nRUNS (run label -> its lines, in order, each with an id):\n"
            f"{json.dumps(payload, ensure_ascii=False, indent=1)}")


class ConsistencyJudge(Protocol):
    async def compare(self, runs: list[RunText]) -> tuple[list[ConsistencyRow], str, str, str]:
        """Rows, overall assessment, how different, reasoning."""


class OpenAIConsistencyJudge:
    """Compares the runs in one call to the chat model (OpenAI Responses API, strict JSON)."""

    def __init__(self, model: str, client: Any = None, effort: str | None = "high"):
        self.model, self.effort, self._client = model, effort, client

    async def compare(self, runs: list[RunText]) -> tuple[list[ConsistencyRow], str, str, str]:
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI()
        out = await ask_json(self._client, self.model, self.effort, consistency_prompt(runs),
                             "citation_consistency", CONSISTENCY_SCHEMA)
        rows = [ConsistencyRow.model_validate(r) for r in out.get("rows") or []]
        return rows, str(out.get("overall") or ""), str(out.get("how_different") or ""), str(out.get("reasoning") or "")


# --- the result ----------------------------------------------------------------------


class GridCell(BaseModel):
    run: str
    line_ids: list[str]
    text: str  # the run's exact lines, put back by code
    citations: str


class GridRow(BaseModel):
    statement: str
    cells: list[GridCell]
    verdict: str
    difference: str


class ConsistencyReport(BaseModel):
    source_file: str
    runs: list[str] = Field(description="Run labels in order, e.g. Run1, Run2")
    summary_files: list[str]
    rows: list[GridRow]
    by_verdict: dict[str, int]
    consistency: float | None = Field(
        description="consistent rows / rows whose statement appears in at least two runs with a citation")
    overall: str
    how_different: str
    reasoning: str
    page: str | None = Field(description="File name of the Word table, e.g. citation_consistency_x_run1_run2.docx")
    errors: list[str]


def build_report(source_file: str, runs: list[RunText], rows: list[ConsistencyRow], overall: str,
                 how_different: str, reasoning: str, errors: list[str]) -> ConsistencyReport:
    """Put the runs' exact text back into the model's rows, and list lines it did not place."""
    text_of = {i: t for r in runs for i, t in r.lines}
    labels = [r.label for r in runs]
    placed: set[str] = set()
    grid: list[GridRow] = []
    for row in rows:
        by_run = {c.run: c for c in row.cells}
        cells = []
        for label in labels:
            c = by_run.get(label)
            ids = [i for i in (c.line_ids if c else []) if i in text_of and i.startswith(f"{label}-")]
            placed.update(ids)
            cells.append(GridCell(run=label, line_ids=ids, text=" ".join(text_of[i] for i in ids),
                                  citations=c.citations if c else ""))
        grid.append(GridRow(statement=row.statement, cells=cells, verdict=row.verdict, difference=row.difference))
    for r in runs:  # nothing silently dropped
        for i, t in r.lines:
            if i not in placed:
                cells = [GridCell(run=label, line_ids=[i] if label == r.label else [],
                                  text=t if label == r.label else "", citations="") for label in labels]
                grid.append(GridRow(statement="(not placed by the model)", cells=cells, verdict="not_placed",
                                    difference="The model did not put this line in any row."))
    counts = {v: sum(g.verdict == v for g in grid) for v in VERDICT_LABEL}
    compared = counts["consistent"] + counts["partly_consistent"] + counts["inconsistent"]
    return ConsistencyReport(
        source_file=source_file, runs=labels, summary_files=[r.summary_file for r in runs], rows=grid,
        by_verdict=counts, consistency=round(counts["consistent"] / compared, 3) if compared else None,
        overall=overall, how_different=how_different, reasoning=reasoning, page=None, errors=errors,
    )


async def compare_runs(source_file: str, runs: list[RunText], judge: ConsistencyJudge) -> ConsistencyReport:
    try:
        rows, overall, how_different, reasoning = await judge.compare(runs)
        errors: list[str] = []
    except Exception as exc:  # noqa: BLE001 - report it; every line is then listed as not placed
        rows, overall, how_different, reasoning = [], "", "", ""
        errors = [f"{type(exc).__name__}: {exc}"]
    return build_report(source_file, runs, rows, overall, how_different, reasoning, errors)


def page_name(source_file: str, runs: list[str], prefix: str = "citation_consistency") -> str:
    """``<prefix>_<source>_run1_run2.docx``; the semantic judgment tool uses the same naming."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source_file.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    return f"{prefix}_{stem}_{'_'.join(r.lower() for r in runs)}.docx"


# --- the spreadsheet-style page --------------------------------------------------------

PAGE_CSS = """
body { font: 13px/1.4 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color:#1f2328; margin:0;
       background:#f6f8fa; }
main { padding: 20px; } h1 { font-size: 20px; margin: 0 0 4px; } .muted { color:#59636e; }
.good { background:#e9f7ef; color:#1e8449; } .fair { background:#fef5e7; color:#b9770e; }
.poor { background:#fdecea; color:#c0392b; }
.card { background:#fff; border:1px solid #d0d7de; border-radius:6px; padding:10px 14px; margin:10px 0; }
"""

# Only the table and the figure tiles, so the main report can include them without restyling its page.
GRID_CSS = """
.summary { display:flex; gap:10px; flex-wrap:wrap; margin:14px 0; }
.summary div { background:#fff; border:1px solid #d0d7de; border-radius:6px; padding:8px 14px; }
.summary b { display:block; font-size:20px; }
.sheet { overflow:auto; max-height:80vh; border:1px solid #9aa4ae; background:#fff; }
table.grid { border-collapse:collapse; font-size:12.5px; min-width:100%; }
.grid th, .grid td { border:1px solid #c8ced4; padding:4px 7px; vertical-align:top; text-align:left; }
.grid thead th { position:sticky; top:0; background:#e8ecef; font-weight:600; z-index:1; }
.grid thead tr.letters th { top:0; background:#dfe3e7; color:#59636e; font-weight:500; text-align:center; }
.grid thead tr.names th { top:23px; }
.grid td.n, .grid th.n { background:#e8ecef; color:#59636e; text-align:right; width:34px; }
.grid td.cite { font-family: ui-monospace, Menlo, Consolas, monospace; white-space:nowrap; }
"""


def _e(x: Any) -> str:
    return escape(str(x), quote=True)


def _letters(n: int) -> list[str]:
    out = []
    for i in range(n):
        s, k = "", i
        while True:
            s = chr(65 + k % 26) + s
            k = k // 26 - 1
            if k < 0:
                break
        out.append(s)
    return out


def grid_table(rep: ConsistencyReport) -> str:
    """The comparison as a spreadsheet: one row per statement, run text and citation side by side."""
    names = ["Statement"]
    for r in rep.runs:
        names += [f"{r} text", f"{r} citation"]
    names += ["Verdict", "Difference"]
    head = ('<tr class="letters"><th class="n"></th>' + "".join(f"<th>{c}</th>" for c in _letters(len(names)))
            + '</tr><tr class="names"><th class="n">1</th>' + "".join(f"<th>{_e(n)}</th>" for n in names) + "</tr>")
    body = []
    for i, row in enumerate(rep.rows, 2):
        cells = [f"<td>{_e(row.statement)}</td>"]
        for c in row.cells:
            cells.append(f"<td>{_e(c.text) or '<span class=muted>(absent)</span>'}</td>")
            cells.append(f'<td class="cite">{_e(c.citations)}</td>')
        cls = VERDICT_CLASS.get(row.verdict, "")
        cells.append(f'<td class="{cls}">{_e(VERDICT_LABEL.get(row.verdict, row.verdict))}</td>')
        cells.append(f"<td>{_e(row.difference)}</td>")
        body.append(f'<tr><td class="n">{i}</td>{"".join(cells)}</tr>')
    return (f'<div class="sheet"><table class="grid"><thead>{head}</thead>'
            f"<tbody>{''.join(body)}</tbody></table></div>")


def summary_tiles(rep: ConsistencyReport) -> str:
    pct = "n/a" if rep.consistency is None else f"{rep.consistency:.0%}"
    tiles = [("Citation consistency", pct)] + [
        (VERDICT_LABEL[k], v) for k, v in rep.by_verdict.items() if v or k in ("consistent", "inconsistent")]
    return '<div class="summary">' + "".join(f"<div><b>{_e(v)}</b>{_e(k)}</div>" for k, v in tiles) + "</div>"


def render_page(rep: ConsistencyReport, generated_at: str | None = None) -> str:
    stamp = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    files = ", ".join(f"{r}: {f}" for r, f in zip(rep.runs, rep.summary_files))
    parts = [f"<h1>Citation consistency: {_e(' vs '.join(rep.runs))}</h1>",
             f'<div class="muted">Source: {_e(rep.source_file)} · {_e(files)} · generated {_e(stamp)}</div>',
             ('<p class="muted">The runs are compared with each other only, not with the source. Citation '
              "consistency = statements whose runs cite the same evidence, out of statements cited in two or "
              "more runs.</p>"),
             summary_tiles(rep)]
    if rep.overall or rep.how_different:
        parts.append(f'<div class="card"><p><b>Citations across runs:</b> {_e(rep.overall)}</p>'
                     f"<p><b>How different the runs are:</b> {_e(rep.how_different)}</p></div>")
    if rep.errors:
        parts.append('<div class="card poor"><b>Errors:</b> ' + _e("; ".join(rep.errors)) + "</div>")
    parts.append(grid_table(rep))
    if rep.reasoning:
        parts.append(f'<details class="card"><summary>Model reasoning</summary><p>{_e(rep.reasoning)}</p></details>')
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Citation consistency: {_e(rep.source_file)}</title><style>{PAGE_CSS}{GRID_CSS}</style></head>"
            f"<body><main>{''.join(parts)}</main></body></html>\n")
