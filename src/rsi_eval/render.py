"""Render the agent's report as readable Markdown."""

from __future__ import annotations

from .report import EvaluationReport
from .self_check import EvalContext


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def render_markdown(report: EvaluationReport, ctx: EvalContext) -> str:
    lines = ["# Summary evaluation report", ""]

    # Overview table: one row per run.
    criteria: list[str] = []
    for ev in report.evaluations:
        for run in ev.runs:
            for s in run.scores:
                if s.criterion not in criteria:
                    criteria.append(s.criterion)
    lines += ["## Overview", ""]
    lines.append("| Source | Summary | Run | " + " | ".join(criteria) + " | Verdict | Issues |")
    lines.append("|" + "---|" * (len(criteria) + 5))
    for ev in report.evaluations:
        for run in ev.runs:
            by_name = {s.criterion: s.score for s in run.scores}
            scores = " | ".join(str(by_name.get(c, "")) for c in criteria)
            lines.append(
                f"| {_cell(ev.source_file)} | {_cell(run.summary_file)} | {run.run or ''} | "
                f"{scores} | {run.verdict} | {len(run.issues)} |"
            )
    lines.append("")

    for ev in report.evaluations:
        lines += [f"## {ev.source_file}", ""]
        if ev.trend:
            lines += [f"**Trend across runs:** {ev.trend}", ""]
        for c in ev.comparisons:
            lines.append(f"### {c.run_a} vs {c.run_b}: {c.relation.replace('_', ' ')}")
            lines.append("")
            lines.append(c.explanation)
            if c.better_run:
                lines.append(f"\nBetter run: **{c.better_run}**")
            for title, items in (
                ("Only in " + c.run_a, c.only_in_a),
                ("Only in " + c.run_b, c.only_in_b),
                ("Contradictions", c.contradictions),
            ):
                if items:
                    lines += ["", f"*{title}:*"] + [f"- {i}" for i in items]
            lines.append("")
        for run in ev.runs:
            lines += [f"### {run.summary_file} ({run.verdict.replace('_', ' ')})", ""]
            for s in run.scores:
                lines.append(f"- **{s.criterion}: {s.score}/5.** {s.rationale}")
            if run.issues:
                lines += ["", "Issues:"]
                for i in run.issues:
                    lines.append(f"- **{i.kind}:** {i.explanation}")
                    if i.summary_quote:
                        lines.append(f"  - Summary: \"{i.summary_quote}\"")
                    if i.source_quote:
                        lines.append(f"  - Source: \"{i.source_quote}\"")
            lines.append("")

    if report.unmatched_sources or report.unmatched_summaries:
        lines += ["## Unmatched files", ""]
        lines += [f"- Source with no summary: {s}" for s in report.unmatched_sources]
        lines += [f"- Summary with no source: {s}" for s in report.unmatched_summaries]
        lines.append("")

    if report.refined_summaries:
        lines += ["## Refined summaries written", ""]
        lines += [f"- {s}" for s in report.refined_summaries] + [""]

    lines += ["## Self-improvement", "", f"**Self-critique:** {report.self_critique}", ""]
    lines.append(f"Self-check submissions: {ctx.attempts}")
    if ctx.unresolved:
        lines += ["", "**Problems still unresolved at the round limit:**"]
        lines += [f"- {p}" for p in ctx.unresolved]
    if report.lessons:
        lines += ["", "**Lessons recorded for next time:**"] + [f"- {l}" for l in report.lessons]
    lines.append("")
    return "\n".join(lines)
