"""Render the agent's report as readable Markdown."""

from __future__ import annotations

from .report import EvaluationReport, unreliable_runs
from .self_check import EvalContext


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def _verdict(verdict: str, unreliable: bool) -> str:
    return f"{verdict} (unreliable)" if unreliable else verdict


def render_markdown(report: EvaluationReport, ctx: EvalContext) -> str:
    lines = ["# Summary evaluation report", ""]
    unreliable = unreliable_runs(report, ctx.unresolved)
    if unreliable:
        lines += [(f"> **Incomplete evaluation.** The report never passed the self-check, so "
                   f"{len(unreliable)} verdict(s) marked *unreliable* rest on evidence that failed the "
                   "checks. See the unresolved problems at the end."), ""]
    if ctx.not_evaluated:
        lines += ["> **Not evaluated: the source looks unreadable.**"]
        lines += [f"> - {src}: {why}. Summaries not scored: {', '.join(sums) or 'none'}."
                  for src, (why, sums) in ctx.not_evaluated.items()]
        lines.append("")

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
                f"{scores} | {_verdict(run.verdict, (ev.source_file, run.summary_file) in unreliable)} | "
                f"{len(run.issues)} |"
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
            flag = (ev.source_file, run.summary_file) in unreliable
            lines += [f"### {run.summary_file} ({_verdict(run.verdict, flag).replace('_', ' ')})", ""]
            for s in run.scores:
                band = f" ({ctx.rubric.band_for(s.score)})" if ctx.rubric else ""
                lines.append(f"- **{s.criterion}: {s.score}/5{band}.** {s.rationale}")
                if s.reasoning:
                    lines.append("  <details><summary>Reasoning</summary>")
                    lines.append("")
                    lines += [f"  {i}. {step}" for i, step in enumerate(s.reasoning, 1)]
                    lines.append("")
                    if s.findings:
                        lines.append("  Findings:")
                        for fd in s.findings:
                            sev = "" if fd.severity == "none" else f", {fd.severity}"
                            quote = f' "{_cell(fd.summary_quote)}"' if fd.summary_quote else ""
                            src = f' (source: "{_cell(fd.source_quote)}")' if fd.source_quote else ""
                            lines.append(f"  - *{fd.label}{sev}*:{quote}{src} {_cell(fd.note)}")
                        lines.append("")
                    lines.append("  Scores considered:")
                    for c in s.candidates:
                        mark = " ✔" if c.score == s.score else ""
                        lines.append(f"  - **{c.score}{mark}**: For: {c.case_for} Against: {c.case_against}")
                    lines.append("  </details>")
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
