"""Tool three: citation consistency. Do a source's summary runs cite the same evidence for the same statements?

Runs only when a source has two or more summaries (Run1, Run2, Run3, ...). The
runs are compared with each other only, never with the source. A model
(``rsi_eval/citation_consistency.py``, one call with high reasoning
effort) lines the runs up statement by statement and judges each pair of
citations by meaning. Code only numbers the lines, puts the exact text back,
counts the verdicts and writes a spreadsheet-style table (a Word document) named after the
runs, e.g. ``output/citation_consistency_<source>_run1_run2.docx``.
"""

from __future__ import annotations

import json

from agents import RunContextWrapper, function_tool

from rsi_eval.docx_report import html_to_docx
from rsi_eval.citation_consistency import (
    compare_runs,
    number_lines,
    page_name,
    render_page,
)
from rsi_eval.self_check import EvalContext


@function_tool
async def citation_consistency(ctx: RunContextWrapper[EvalContext], source_file: str) -> str:
    """Compare the citations of every summary run of one source with each other (not with the source).

    Use it for every source that has two or more summaries (the self-check asks
    for it). Returns JSON: the citation consistency figure (statements whose runs
    cite the same evidence, out of statements cited in two or more runs), counts
    per verdict, the model's overall assessment and how different the runs are,
    and the rows that are not consistent. The full table is written to output/ as
    a Word document and goes into the report automatically.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
    """
    state = ctx.context
    inv = state.inventory
    names = inv.suggested_pairs.get(source_file)
    if names is None:
        return f"Unknown source '{source_file}'."
    by_rel = {s.rel: s for s in inv.summaries}
    runs = []
    for i, name in enumerate(names, 1):
        s = by_rel[name]
        if not s.text:
            continue
        label = f"Run{s.run}" if s.run is not None else f"Summary{i}"
        runs.append(number_lines(label, name, s.text))
    if len(runs) < 2:
        return f"'{source_file}' has {len(runs)} readable summary run(s); citation consistency needs two or more."
    if state.consistency_judge is None:
        return "No model is configured for citation consistency, so the runs cannot be compared."

    report = await compare_runs(source_file, runs, state.consistency_judge)
    report.page = page_name(source_file, report.runs)
    if state.workspace_root is not None:
        out = state.workspace_root / "output"
        out.mkdir(parents=True, exist_ok=True)
        html_to_docx(render_page(report), out / report.page)
    state.consistency_results[source_file] = report
    return json.dumps({
        "source_file": source_file,
        "runs": dict(zip(report.runs, report.summary_files)),
        "citation_consistency": report.consistency,
        "by_verdict": report.by_verdict,
        "overall": report.overall,
        "how_different": report.how_different,
        "not_consistent": [
            {"statement": r.statement, "verdict": r.verdict, "difference": r.difference,
             "citations": {c.run: c.citations for c in r.cells}}
            for r in report.rows if r.verdict not in ("consistent", "uncited")
        ],
        "page": f"output/{report.page}",
        "errors": report.errors,
    }, indent=1, ensure_ascii=False)
