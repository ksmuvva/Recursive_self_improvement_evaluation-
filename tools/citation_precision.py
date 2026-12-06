"""Tool two: citation precision. Do the summary's citations point to the parts of the source that say it?

For every cited sentence, code expands the citation (``[AIR Question 36-40]``
becomes Q36 to Q40), fetches those parts of the source, flags any the source
does not have, and finds uncited parts that match the sentence better. A model
then judges, with high reasoning effort, which cited parts support the sentence
(``rsi_eval/citation_judge.py``, a DSPy program). Code counts the results into a
precision figure.

The result is kept for the report (JSON, Markdown and HTML show it in their own
section; it is not one of the rubric's metrics), and a summary of it comes back
to the agent.
"""

from __future__ import annotations

import json

from agents import RunContextWrapper, function_tool

from rsi_eval.cases import load_summary_text
from rsi_eval.citations import check_citations, has_citations
from rsi_eval.inventory import source_problem
from rsi_eval.self_check import EvalContext


@function_tool
async def citation_precision(ctx: RunContextWrapper[EvalContext], source_file: str, summary_file: str) -> str:
    """Check every citation in one summary against the cited parts of its source.

    Run it for every summary that contains citations (the self-check asks for it).
    Returns JSON: citation precision (cited source parts that really support their
    sentence / all cited parts), claim accuracy (sentences whose citation is fully
    accurate / cited sentences), counts per verdict, and an observation for each
    citation that is not accurate: too wide (cites parts that do not say it), too
    narrow (misses a part that does), wrong (points elsewhere), unsupported, or
    citing something the source does not have. The full result goes into the
    report automatically; mention the most serious observations in your issues.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
        summary_file: The summary's file name.
    """
    state = ctx.context
    cfg = state.citation_config
    if cfg is None:
        return "No citation config is loaded (rubric/citations.json), so citations cannot be checked."
    source_text = state.inventory.source_text(source_file)
    if source_text is None:
        return f"Unknown or unreadable source '{source_file}'."
    summary_text = load_summary_text(state.inventory, summary_file, state.workspace_root)
    if summary_text is None:
        return f"Unknown or unreadable summary '{summary_file}'."
    problem = source_problem(source_text, [summary_text])
    if problem:
        return f"Not checked: the source '{source_file}' looks unreadable: {problem}."
    if not has_citations(summary_text, cfg):
        return f"'{summary_file}' has no citations in the '{cfg.name}' format, so there is nothing to check."

    report = await check_citations(source_file, summary_file, source_text, summary_text, cfg,
                                   state.citation_judge)
    state.citation_results[(source_file, summary_file)] = report
    out = {
        "source_file": source_file,
        "summary_file": summary_file,
        "citation_precision": report.precision,
        "claim_accuracy": report.claim_accuracy,
        "citations": report.citations,
        "cited_refs": report.cited_refs,
        "supporting_refs": report.supporting_refs,
        "by_verdict": report.by_verdict,
        "observations": [
            {"claim": c.id, "sentence": c.sentence, "verdict": c.verdict, "observation": c.observation,
             "unsupporting_refs": c.unsupporting_refs, "should_cite": c.should_cite,
             "missing_refs": c.missing_refs}
            for c in report.observations
        ],
        "uncited_sentences": report.uncited_sentences,
        "errors": report.errors,
    }
    if state.citation_judge is None:
        out["note"] = "No judging model is configured: only the checks done by code ran."
    return json.dumps(out, indent=1, ensure_ascii=False)
