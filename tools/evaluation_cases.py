"""Tool one: identify each source with its summaries and runs, and score them.

Four tools the agent can choose to call:

- ``find_evaluation_cases``: every source with its summaries ordered by run
  (Run1, Run2, ...). The pairing comes from file names and is checked against
  content, with warnings for anything odd.
- ``score_summary``: a model scores one summary on every rubric metric, each
  metric following its own skill, and code checks every score against the
  rubric's rules (see ``rsi_eval/scorer.py``).
- ``open_evaluation_case``: one source and its runs, with numbered sentences,
  the source sentences each summary sentence most resembles, numbers that are
  not in the source, and a run-by-run comparison.
- ``allowed_score_range``: checks a metric's findings against the texts and the
  rubric, and returns the scores those findings allow. Use it when revising a
  score; ``submit_evaluation`` applies the same rules.

Identifying cases, opening them and checking ranges are exact code ("program of
thought"); judging a summary is done by the scoring model, using the skills.
"""

from __future__ import annotations

import json

from agents import RunContextWrapper, function_tool

from rsi_eval.cases import find_cases, load_summary_text, open_case
from rsi_eval.inventory import source_problem
from rsi_eval.report import Finding
from rsi_eval.scorer import score_summary as run_scorer
from rsi_eval.self_check import EvalContext, check_findings, describe_range

MAX_SOURCE_SENTENCES = 1500  # a 125-question interview is about 430 units: show it all
MAX_SENTENCE_CHARS = 400


def _clip(text: str, n: int = MAX_SENTENCE_CHARS) -> str:
    return text if len(text) <= n else text[: n - 3] + "..."


@function_tool
def find_evaluation_cases(ctx: RunContextWrapper[EvalContext]) -> str:
    """List every source document with its summaries, ordered by run, plus anything that needs checking.

    Call this first to plan the evaluation. For each source it gives the summaries
    paired with it (by file name), each summary's run number, length, compression
    (summary words / source words) and content fit (share of the summary's
    content words found in the source, 0 to 1). Warnings flag unreadable or empty
    files, run numbers that repeat or skip, and summaries whose content fits
    another source better than the one their name points to. Unmatched summaries
    come with the source their content fits best, if any.
    """
    result = find_cases(ctx.context.inventory)
    lines = [f"{len(result.cases)} source(s)."]
    for case in result.cases:
        runs = len(case.runs)
        kind = "no summaries" if runs == 0 else "1 summary" if runs == 1 else f"{runs} runs: compare them"
        lines.append(f"\n## {case.source_file} ({case.source_words} words; {kind})")
        for r in case.runs:
            run = f"Run{r.run}" if r.run is not None else "no run number"
            comp = f"{r.compression:.0%}" if r.compression is not None else "n/a"
            lines.append(f"- {r.summary_file} | {run} | {r.words} words | compression {comp} "
                         f"| content fit {r.content_fit:.2f}" + ("" if r.readable else " | UNREADABLE"))
        lines += [f"  warning: {w}" for w in case.warnings]
    if result.unmatched_summaries:
        lines.append("\n## Summaries with no source by name")
        for u in result.unmatched_summaries:
            hint = (f"content fits {u['suggested_source']} ({u['content_fit']:.2f})"
                    if u["suggested_source"] else "no source fits its content")
            lines.append(f"- {u['summary_file']}: {hint}")
    if result.skipped_files:
        lines.append("\nSkipped (unsupported format): " + ", ".join(result.skipped_files))
    lines += [f"warning: {w}" for w in result.warnings]
    return "\n".join(lines)


@function_tool
async def score_summary(
    ctx: RunContextWrapper[EvalContext], source_file: str, summary_file: str, metrics: list[str] | None
) -> str:
    """Score one summary against its source on the rubric metrics, using a model and the metric skills.

    For each metric, a scoring model follows that metric's skill (definition,
    anchors, SME steps, finding labels, scoring rules) and returns findings with
    exact quotes, its reasoning, the candidate scores it weighed, the score and
    a rationale. Code then checks each answer against the rubric (quotes in the
    texts, valid labels, score inside the range its findings allow) and gives
    the model one chance to fix any problem.

    Returns JSON: per metric the score object (ready to put in your report's
    `scores`), the allowed range, and any problems still open, plus the verdict
    the rubric gives. Review it: you may correct a finding and re-score, but keep
    each score inside the range its findings allow.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
        summary_file: The summary's file name (or refined/<name> for a refined summary).
        metrics: Metrics to score; null for every rubric metric.
    """
    state = ctx.context
    if state.rubric is None:
        return "No rubric is loaded, so there is nothing to score against."
    source_text = state.inventory.source_text(source_file)
    if source_text is None:
        return f"Unknown or unreadable source '{source_file}'."
    summary_text = load_summary_text(state.inventory, summary_file, state.workspace_root)
    if summary_text is None:
        return f"Unknown or unreadable summary '{summary_file}'."
    problem = source_problem(source_text, [summary_text])
    if problem:  # scoring would judge every sentence against the wrong text
        return (f"Not scored: the source '{source_file}' looks unreadable: {problem}. "
                "Report this instead of scoring.")
    wanted = metrics or state.rubric.metric_names
    chosen = [state.rubric.metric(m) for m in wanted]
    unknown = [m for m, metric in zip(wanted, chosen) if metric is None]
    if unknown:
        return f"Not rubric metrics: {', '.join(unknown)}. Metrics: {', '.join(state.rubric.metric_names)}."

    results = await run_scorer(state.rubric, source_text, summary_text, chosen,
                               skills_dir=state.skills_dir, model=state.scorer_model, say=state.say,
                               lessons=state.lessons)
    out = {"source_file": source_file, "summary_file": summary_file, "metrics": {}}
    for name, r in results.items():
        out["metrics"][name] = {
            "score": r.score.model_dump() if r.score else None,
            "allowed_range": r.allowed,
            "open_problems": r.problems,
            "tries": r.tries,
            "error": r.error,
        }
    scored = {n: r.score.score for n, r in results.items() if r.score}
    if set(scored) == set(state.rubric.metric_names):
        out["verdict"] = state.rubric.verdict_for(scored)
    return json.dumps(out, indent=1)


@function_tool
def open_evaluation_case(
    ctx: RunContextWrapper[EvalContext], source_file: str, summary_files: list[str] | None
) -> str:
    """Open one source with its summaries, sentence by sentence, with exact measurements.

    Source sentences are numbered S1, S2, ...; the first summary's A1, A2, ..., the
    second's B1, B2, ..., and so on. For each summary sentence you get the source
    sentences it most resembles (with the share of its content words found
    there), any number in it that does not appear in the source, and a flag when
    little of it can be found in the source. For two or more runs you get, per
    pair, their overall similarity, which sentences say the same thing, which
    appear in only one run, and numbers that appear in only one run.

    These are measurements, not verdicts: a low match can be a fair paraphrase,
    and a number not in the source can be correct arithmetic. Check them against
    the text before recording a finding.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
        summary_files: Summaries to open, in order; null for all of the source's summaries.
    """
    state = ctx.context
    inv = state.inventory
    source_text = inv.source_text(source_file)
    if source_text is None:
        known = ", ".join(s.rel for s in inv.sources)
        return f"Unknown or unreadable source '{source_file}'. Sources: {known}"
    names = summary_files or inv.suggested_pairs.get(source_file, [])
    texts, missing = {}, []
    for name in names:
        text = load_summary_text(inv, name, state.workspace_root)
        if text is None:
            missing.append(name)
        else:
            texts[name] = text
    if not texts:
        return f"No readable summaries to open for '{source_file}'." + (
            f" Not found: {', '.join(missing)}." if missing else "")

    view = open_case(source_text, texts)
    lines = [f"# {source_file}"]
    if missing:
        lines.append(f"Not found or unreadable: {', '.join(missing)}")
    lines.append(f"\n## Source sentences ({len(view.source_sentences)})")
    for sid, sent in view.source_sentences[:MAX_SOURCE_SENTENCES]:
        lines.append(f"{sid}: {_clip(sent)}")
    if len(view.source_sentences) > MAX_SOURCE_SENTENCES:
        lines.append(f"... {len(view.source_sentences) - MAX_SOURCE_SENTENCES} more: read the source text file.")

    for name, rows in view.summaries.items():
        s = view.stats[name]
        comp = f"{s['compression']:.0%}" if s["compression"] is not None else "n/a"
        lines.append(f"\n## {name}: {s['words']} words, {s['sentences']} sentences, compression {comp}, "
                     f"content fit {s['content_fit']:.2f}")
        for r in rows:
            match = ", ".join(f"{i} ({c:.2f})" for i, c in r.best_source) or "no close match"
            flags = []
            if r.numbers_not_in_source:
                flags.append("numbers not in source: " + ", ".join(r.numbers_not_in_source))
            if r.low_support:
                flags.append("little of this is in the source")
            lines.append(f"{r.sentence_id}: {_clip(r.text)}\n    resembles {match}"
                         + ("".join(f"\n    CHECK: {f}" for f in flags)))

    for d in view.run_diffs:
        lines.append(f"\n## {d.run_a} vs {d.run_b}: similarity {d.similarity:.2f}")
        lines.append("same point: " + (", ".join(f"{a}~{b} ({s:.2f})" for a, b, s in d.matched) or "none"))
        lines.append(f"only in {d.run_a}: " + (", ".join(d.only_in_a) or "none"))
        lines.append(f"only in {d.run_b}: " + (", ".join(d.only_in_b) or "none"))
        if d.numbers_only_in_a or d.numbers_only_in_b:
            lines.append(f"numbers only in {d.run_a}: {', '.join(d.numbers_only_in_a) or 'none'}; "
                         f"only in {d.run_b}: {', '.join(d.numbers_only_in_b) or 'none'}")
    return "\n".join(lines)


@function_tool
def allowed_score_range(
    ctx: RunContextWrapper[EvalContext],
    criterion: str,
    source_file: str,
    summary_file: str,
    findings: list[Finding],
) -> str:
    """Check one metric's findings and get the scores they allow under the rubric.

    Quotes are checked against the texts, labels and severities against the
    metric's skill, and the findings are counted by severity to find the
    rubric's allowed score range. Pick the final score inside that range with
    your tree of thought. If you believe the right score is outside it, one of
    your findings is wrong: fix the finding, not the score.

    Args:
        criterion: The metric, e.g. coherence, fluency, relevance or consistency.
        source_file: The source's file name.
        summary_file: The summary's file name (or refined/<name> for a refined summary).
        findings: Your findings for this metric, as you will submit them.
    """
    state = ctx.context
    if state.rubric is None:
        return "No rubric is loaded, so there are no scoring rules to apply."
    metric = state.rubric.metric(criterion)
    if metric is None:
        return f"'{criterion}' is not a rubric metric. Metrics: {', '.join(state.rubric.metric_names)}."
    summary_text = load_summary_text(state.inventory, summary_file, state.workspace_root)
    if summary_text is None:
        return f"Unknown or unreadable summary '{summary_file}'."
    source_text = state.inventory.source_text(source_file)
    problems, pairs = check_findings(f"'{metric.name}'", findings, metric, summary_text, source_text,
                                     state.rubric.leak_checks, state.rubric.calibration)
    if pairs is None:
        return f"'{metric.name}' has no scoring rules in the rubric."
    (lo, hi), rule, counts = metric.scoring.allowed_range(pairs)
    found = ", ".join(f"{int(counts[k])} {k}" for k in ("critical", "major", "minor") if counts[k])
    lines = [
        f"Allowed score for {metric.name}: {describe_range(lo, hi)}.",
        f"Findings: {int(counts['findings'])} ({found or 'no problems'}).",
        f"Rule: {rule.why if rule else 'no rule matched'}",
    ]
    if problems:
        lines.append("Fix these before relying on the range:")
        lines += [f"- {p}" for p in problems]
    return "\n".join(lines)
