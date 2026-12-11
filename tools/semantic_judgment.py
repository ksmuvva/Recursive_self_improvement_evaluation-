"""Tool four: semantic judgment. Do a source's summary runs say the same things?

Runs only when a source has two or more summaries (Run1, Run2, Run3, ...). Every
sentence of each run is checked against the other run: same meaning, partly, or
only in this run. The embedding model gives the similarity of two sentences; the
chat model reads both runs and gives the verdict (``"judge": false`` in
``rubric/semantic_judgment.json`` leaves the verdict to the embeddings). Short
lines such as ids and dates are compared word for word. The runs are compared
with each other only, never with the source. Vectors are kept in memory only: no
vector database. The result is written to
``output/semantic_judgment_<source>_run1_run2.docx``.
"""

from __future__ import annotations

import json

from agents import RunContextWrapper, function_tool

from rsi_eval.docx_report import html_to_docx
from rsi_eval.citation_consistency import page_name
from rsi_eval.self_check import EvalContext
from rsi_eval.semantic_judgment import SemanticConfig, judge_runs, prepare_run, render_page


@function_tool
async def semantic_judgment(ctx: RunContextWrapper[EvalContext], source_file: str) -> str:
    """Compare every summary run of one source with each other (not with the source), sentence by sentence.

    Use it for every source that has two or more summaries (the self-check asks
    for it). Returns JSON per pair of runs: the overall semantic similarity score
    (0 to 1: 1 = the runs say the same things, 0 = nothing in common) and its
    result in words; per run how many of its sentences the other run states,
    states only partly, or does not state, and that run's own score; the
    sentences that are only in one run; the partly stated ones with what
    differs; and the short lines (ids, dates) that differ. It says what is in one
    run and not the other. It does not say which run is right: check the source
    for that. The page is written to output/ and goes into the report
    automatically.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
    """
    state = ctx.context
    inv = state.inventory
    names = inv.suggested_pairs.get(source_file)
    if names is None:
        return f"Unknown source '{source_file}'."
    cfg = state.semantic_config or SemanticConfig()
    pattern = state.citation_config.citation if (cfg.strip_citations and state.citation_config) else None
    by_rel = {s.rel: s for s in inv.summaries}
    runs = []
    for i, name in enumerate(names, 1):
        s = by_rel[name]
        if not s.text:
            continue
        label = f"Run{s.run}" if s.run is not None else f"Summary{i}"
        run = prepare_run(label, name, s.text, pattern)
        if run.sentences:
            runs.append(run)
    if len(runs) < 2:
        return f"'{source_file}' has {len(runs)} readable summary run(s); semantic judgment needs two or more."
    if state.semantic_embedder is None:
        return "No embedding model is configured, so the runs cannot be compared."

    judge = state.semantic_judge if cfg.judge else None
    state.say(f"embedding {len(runs)} runs of {source_file} with {getattr(state.semantic_embedder, 'model', '')}"
              + (f"; verdicts from {getattr(judge, 'model', '')}" if judge is not None else ""))
    report = await judge_runs(source_file, runs, state.semantic_embedder, cfg, judge)
    report.page = page_name(source_file, report.runs, prefix="semantic_judgment")
    if state.workspace_root is not None:
        out = state.workspace_root / "output"
        out.mkdir(parents=True, exist_ok=True)
        html_to_docx(render_page(report), out / report.page)
    state.semantic_results[source_file] = report

    def counts(p, run: str) -> dict:
        return {"sentences": len(p.side(run)), "same": len(p.having(run, "same")),
                "partly": len(p.having(run, "partial")), "only_in_this_run": len(p.having(run, "only")),
                "score": p.score_a if run == p.run_a else p.score_b}

    return json.dumps({
        "source_file": source_file,
        "runs": dict(zip(report.runs, report.summary_files)),
        "embedding_model": report.model,
        "verdicts_by": report.judge_model or "embeddings only (can miss a difference)",
        "pairs": [{
            "runs": f"{p.run_a} vs {p.run_b}", "overall_score": p.score, "result": p.band,
            "how_the_score_is_worked_out": f"average over all sentences of both runs: same = 1, partly = "
                                           f"{p.partly_weight:g}, only in one run = 0",
            "sentences_stated_by_both": f"{p.shared:.0%}",
            p.run_a: counts(p, p.run_a), p.run_b: counts(p, p.run_b),
            f"only_in_{p.run_a}": [m.sentence for m in p.only_in_a],
            f"only_in_{p.run_b}": [m.sentence for m in p.only_in_b],
            "partly_stated": [{"run": run, "sentence": m.sentence, "closest_in_other_run": m.closest,
                               "what_differs": m.note}
                              for run in (p.run_a, p.run_b) for m in p.having(run, "partial")],
            "short_lines_that_differ": [{"line": s.line, p.run_a: s.a, p.run_b: s.b} for s in p.short_differences],
            "sentences_judged_by_embeddings_only": p.by_embeddings,
        } for p in report.pairs],
        "most_different": f"{report.lowest.run_a} vs {report.lowest.run_b}" if report.lowest else None,
        "page": f"output/{report.page}",
        "errors": report.errors,
    }, indent=1, ensure_ascii=False)
