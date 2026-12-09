"""Render the agent's report as readable Markdown."""

from __future__ import annotations

from .report import EvaluationReport, unreliable_runs
from .self_check import EvalContext


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


VERDICT_TEXT = {"accurate": "accurate", "partly_accurate": "partly accurate", "inaccurate": "inaccurate",
                "unsupported": "unsupported", "not_judged": "not judged"}


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def citation_markdown(results: list) -> list[str]:
    """The citation precision section: one figure per summary, then each observation."""
    if not results:
        return []
    lines = ["## Citation precision", "",
             ("Citation precision = cited source parts that support their sentence / all cited parts. "
              "Claim accuracy = cited sentences whose citation is fully accurate / all cited sentences."), "",
             "| Source | Summary | Citations | Citation precision | Claim accuracy | Not accurate |",
             "|---|---|---|---|---|---|"]
    for r in results:
        bad = sum(v for k, v in r.by_verdict.items() if k != "accurate")
        lines.append(f"| {_cell(r.source_file)} | {_cell(r.summary_file)} | {r.citations} | "
                     f"{_pct(r.precision)} ({r.supporting_refs}/{r.cited_refs}) | {_pct(r.claim_accuracy)} | {bad} |")
    lines.append("")
    for r in results:
        lines += [f"### Citation observations: {r.summary_file}", ""]
        obs = r.observations
        if not obs:
            lines += ["Every citation points to the parts of the source that say it.", ""]
        for c in obs:
            extra = []
            if c.unsupporting_refs:
                extra.append("does not support it: " + ", ".join(c.unsupporting_refs))
            if c.should_cite:
                extra.append("should also cite: " + ", ".join(c.should_cite))
            lines.append(f"- **{c.id}, {VERDICT_TEXT.get(c.verdict, c.verdict)}** {' '.join(c.citations)}: "
                         f"\"{_cell(c.sentence)}\"")
            if c.observation:
                lines.append(f"  - {_cell(c.observation)}")
            if extra:
                lines.append(f"  - {'; '.join(extra)}")
        if r.uncited_sentences:
            lines += ["", f"Sentences with no citation ({len(r.uncited_sentences)}):"]
            lines += [f"- \"{_cell(s)}\"" for s in r.uncited_sentences]
        if r.errors:
            lines += ["", "Errors:"] + [f"- {_cell(e)}" for e in r.errors]
        lines.append("")
    return lines


def consistency_markdown(results: list) -> list[str]:
    """Citation consistency across runs: the figure per source and every row that is not consistent."""
    if not results:
        return []
    from .citation_consistency import VERDICT_LABEL as LABEL

    lines = ["## Citation consistency across runs", "",
             "The runs of each source are compared with each other only, not with the source.", "",
             "| Source | Runs | Citation consistency | Consistent | Partly | Inconsistent | Only in some runs |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        v = r.by_verdict
        lines.append(f"| {_cell(r.source_file)} | {' vs '.join(r.runs)} | {_pct(r.consistency)} | "
                     f"{v['consistent']} | {v['partly_consistent']} | {v['inconsistent']} | {v['only_in_some_runs']} |")
    lines.append("")
    for r in results:
        lines += [f"### {r.source_file}: {' vs '.join(r.runs)}", ""]
        if r.page:
            lines += [f"Full table: `output/{r.page}`", ""]
        if r.overall:
            lines += [f"**Citations across runs:** {r.overall}", ""]
        if r.how_different:
            lines += [f"**How different the runs are:** {r.how_different}", ""]
        for row in r.rows:
            if row.verdict in ("consistent", "uncited"):
                continue
            cites = "; ".join(f"{c.run}: {c.citations or '(none)'}" for c in row.cells)
            lines.append(f"- **{LABEL.get(row.verdict, row.verdict)}**: {_cell(row.statement)} ({_cell(cites)})")
            if row.difference:
                lines.append(f"  - {_cell(row.difference)}")
        if r.errors:
            lines += ["", "Errors:"] + [f"- {_cell(e)}" for e in r.errors]
        lines.append("")
    return lines


def semantic_markdown(results: list) -> list[str]:
    """Semantic judgment: for every pair of runs, how many sentences both state and which are in one only."""
    if not results:
        return []
    lines = ["## Semantic judgment across runs", "",
             "Every sentence of each run is checked against the other run: does the other run state the same "
             "point? The runs are compared with each other only, not with the source. The overall score is the "
             "average over all sentences of both runs (same = 1, partly less, only in one run = 0): 1 = the "
             "runs say the same things, 0 = nothing in common. Counts are sentences: same / partly / only in "
             "that run.", "",
             "| Source | Pair | Overall score | Result | Run A: same / partly / only (score) | "
             "Run B: same / partly / only (score) | Verdicts by |",
             "|---|---|---|---|---|---|---|"]

    def counts(p, run: str, score: float | None) -> str:
        return (" / ".join(str(len(p.having(run, s))) for s in ("same", "partial", "only"))
                + (f" ({score:.2f})" if score is not None else ""))

    for r in results:
        for p in r.pairs:
            by = p.judge_model or "embeddings only"
            if p.judge_model and p.by_embeddings:
                by += f" ({p.by_embeddings} sentence(s) by embeddings only)"
            score = "n/a" if p.score is None else f"{p.score:.2f}"
            lines.append(f"| {_cell(r.source_file)} | {p.run_a} vs {p.run_b} | **{score}** | {_cell(p.band)} | "
                         f"{counts(p, p.run_a, p.score_a)} | {counts(p, p.run_b, p.score_b)} | {_cell(by)} |")
        for e in r.errors:
            lines.append(f"| {_cell(r.source_file)} | problem | | {_cell(e)} | | | |")
    lines.append("")
    for r in results:
        for p in r.pairs:
            for run, other in ((p.run_a, p.run_b), (p.run_b, p.run_a)):
                only = p.having(run, "only")
                if only:
                    lines.append(f"Only in {run}, not stated by {other} ({r.source_file}):")
                    lines += [f"- {_cell(m.sentence)}" for m in only]
                    lines.append("")
                partly = p.having(run, "partial")
                if partly:
                    lines.append(f"In {run}, only partly stated by {other} ({r.source_file}):")
                    lines += [f"- {_cell(m.sentence)}" + (f" ({_cell(m.note)})" if m.note else "") for m in partly]
                    lines.append("")
            different = p.short_differences
            if different:
                lines.append(f"Short lines that differ ({r.source_file}, {p.run_a} vs {p.run_b}):")
                lines += [f"- {_cell(s.line)}: {p.run_a} {_cell(s.a) or 'does not have it'}; "
                          f"{p.run_b} {_cell(s.b) or 'does not have it'}" for s in different]
                lines.append("")
        if r.page:
            lines += [f"Every sentence, side by side: `output/{r.page}`", ""]
    return lines


def _verdict(verdict: str, unreliable: bool) -> str:
    return f"{verdict} (unreliable)" if unreliable else verdict


NO_SCORING_NOTE = ("Summary scoring was not chosen for this run, so the summaries were not scored: there are no "
                   "metric scores, verdicts or issues below.")


def tools_note(chosen: tuple[str, ...], not_chosen: tuple[str, ...]) -> list[str]:
    """Which tools the user chose for this run. Nothing when all tools ran."""
    if not not_chosen:
        return []
    return [f"**Tools chosen for this run:** {', '.join(chosen) or 'none'}  ",
            f"**Not chosen, so not run:** {', '.join(not_chosen)}", ""]


def render_markdown(report: EvaluationReport, ctx: EvalContext) -> str:
    lines = ["# Summary evaluation report", ""]
    from .faithfulness import glance_markdown

    lines += glance_markdown(list(ctx.semantic_results.values()),
                             [r for rs in getattr(ctx, "faithfulness_results", {}).values() for r in rs])
    lines += tools_note(ctx.chosen, ctx.not_chosen)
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
    if not ctx.scoring_required:  # the files that were looked at, without scores
        lines += [NO_SCORING_NOTE, "", "| Source | Summary | Run | Summary scoring |", "|---|---|---|---|"]
        lines += [f"| {_cell(ev.source_file)} | {_cell(run.summary_file)} | {run.run or ''} | not scored |"
                  for ev in report.evaluations for run in ev.runs]
    else:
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

    for ev in report.evaluations if ctx.scoring_required else []:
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

    lines += citation_markdown(list(ctx.citation_results.values()))
    lines += consistency_markdown(list(ctx.consistency_results.values()))
    lines += semantic_markdown(list(ctx.semantic_results.values()))
    if getattr(ctx, "semantic_skipped", None):
        lines += ["## Semantic judgment across runs", "", f"**Not run.** {ctx.semantic_skipped}", ""]
    from .faithfulness import markdown_section

    lines += markdown_section([r for rs in getattr(ctx, "faithfulness_results", {}).values() for r in rs])
    if getattr(ctx, "faithfulness_skipped", None):
        lines += ["## Source faithfulness", "", f"**Not run.** {ctx.faithfulness_skipped}", ""]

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
