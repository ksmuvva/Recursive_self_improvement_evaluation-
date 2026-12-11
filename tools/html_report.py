"""Tool: write the evaluation report as a Word document.

The page is self-contained (no scripts or external files), so it opens straight
from disk. It shows every metric score for every summary: an overview grid, a
metric-by-run table for sources with several runs, then each run's scores with
their evidence, reasoning and candidate scores, the issues, run comparisons and
the self-check record. At the end of every run the final, checked report is also
written as Word next to the JSON and Markdown reports.
"""

from __future__ import annotations

import re

from agents import RunContextWrapper, function_tool

from rsi_eval.docx_report import html_to_docx
from rsi_eval.render_html import render_html
from rsi_eval.report import EvaluationReport
from rsi_eval.self_check import EvalContext


@function_tool
def write_html_report(
    ctx: RunContextWrapper[EvalContext], report: EvaluationReport, file_name: str | None
) -> str:
    """Write an evaluation report as a Word document showing all the metric scores.

    Use it to produce a readable version of your report (for example a draft to
    review before you submit). It is written to output/<file_name>.docx in your
    workspace and copied to the user's output folder when the run ends. This does
    not submit the report: call submit_evaluation for that.

    Args:
        report: The evaluation report, in the same shape as for submit_evaluation.
        file_name: Name for the page without folders, e.g. "draft_report"; null for "report".
    """
    state = ctx.context
    if state.workspace_root is None:
        return "No workspace is available, so the page cannot be written."
    stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", (file_name or "report").removesuffix(".docx").removesuffix(".html")).strip("_") or "report"
    path = html_to_docx(render_html(report, state.rubric, attempts=state.attempts or None),
                        state.workspace_root / "output" / f"{stem}.docx")
    runs = sum(len(ev.runs) for ev in report.evaluations)
    return (f"Wrote output/{path.name}: {len(report.evaluations)} source(s), {runs} summary(ies), "
            f"{sum(len(r.scores) for ev in report.evaluations for r in ev.runs)} metric scores.")
