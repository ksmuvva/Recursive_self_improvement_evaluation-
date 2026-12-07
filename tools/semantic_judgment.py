"""Tool four: semantic judgment. How close in meaning are a source's summary runs?

Runs only when a source has two or more summaries (Run1, Run2, Run3, ...). Each
run is turned into an embedding and every pair of runs gets a cosine similarity
(1 = same meaning). The runs are compared with each other only, never with the
source. Vectors are kept in memory only: no vector database. The bands that turn
a cosine into words are in ``rubric/semantic_judgment.json``. The result is
written to ``output/semantic_judgment_<source>_run1_run2.html``.
"""

from __future__ import annotations

import json

from agents import RunContextWrapper, function_tool

from rsi_eval.citation_consistency import page_name
from rsi_eval.self_check import EvalContext
from rsi_eval.semantic_judgment import SemanticConfig, judge_runs, prepare_run, render_page


@function_tool
async def semantic_judgment(ctx: RunContextWrapper[EvalContext], source_file: str) -> str:
    """Compare the meaning of every summary run of one source with each other (not with the source).

    Use it for every source that has two or more summaries (the self-check asks
    for it). Returns JSON per pair of runs: the overall cosine similarity (1 =
    same meaning, lower = more different) and its band; sentence by sentence
    (each sentence against its closest sentence in the other run) the average
    similarity and coverage in both directions, the sentences only in one run,
    and the reworded ones; and the most different pair. Cosine shows overall closeness only: it does not find
    contradictions or say which run is right, so read the runs where it is low.
    The page is written to output/ and goes into the report automatically.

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

    state.say(f"embedding {len(runs)} runs of {source_file} with {getattr(state.semantic_embedder, 'model', '')}")
    report = await judge_runs(source_file, runs, state.semantic_embedder, cfg)
    report.page = page_name(source_file, report.runs, prefix="semantic_judgment")
    if state.workspace_root is not None:
        out = state.workspace_root / "output"
        out.mkdir(parents=True, exist_ok=True)
        (out / report.page).write_text(render_page(report), encoding="utf-8")
    state.semantic_results[source_file] = report
    return json.dumps({
        "source_file": source_file,
        "runs": dict(zip(report.runs, report.summary_files)),
        "embedding_model": report.model,
        "pairs": [{
            "runs": f"{p.run_a} vs {p.run_b}", "overall_cosine": p.cosine, "band": p.band,
            f"avg_sentence_similarity_{p.run_a}_to_{p.run_b}": p.avg_a_to_b,
            f"avg_sentence_similarity_{p.run_b}_to_{p.run_a}": p.avg_b_to_a,
            f"coverage_of_{p.run_a}_in_{p.run_b}": p.coverage_a,
            f"coverage_of_{p.run_b}_in_{p.run_a}": p.coverage_b,
            f"only_in_{p.run_a}": [m.sentence for m in p.only_in_a],
            f"only_in_{p.run_b}": [m.sentence for m in p.only_in_b],
            "reworded": [{"sentence": m.sentence, "closest": m.closest, "cosine": m.cosine}
                         for m in p.a_to_b if m.level == "fair"],
        } for p in report.pairs],
        "most_different": f"{report.lowest.run_a} vs {report.lowest.run_b}" if report.lowest else None,
        "page": f"output/{report.page}",
        "errors": report.errors,
    }, indent=1, ensure_ascii=False)
