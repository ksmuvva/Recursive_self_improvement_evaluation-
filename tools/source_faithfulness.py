"""Tool five: source faithfulness. Does each summary say only what its source says?

Every sentence of every summary of one source is checked against the source
itself (semantic judgment compares runs with each other; this compares each run
with the source). The source is embedded sentence by sentence; the embedding model
retrieves the 20 closest source sentences for each summary sentence, the chat model
reranks them down to 5, then reads each with one sentence either side and gives an NLI verdict: supported, partial,
contradicted or not in the source. Needs OPENAI_EMBEDDING_MODEL, like semantic
judgment. The page is written to ``output/source_faithfulness_<source>_<runs>.docx``.
"""

from __future__ import annotations

import json
import os

from agents import RunContextWrapper, function_tool

from rsi_eval.docx_report import html_to_docx
from rsi_eval.citation_consistency import page_name
from rsi_eval.faithfulness import (
    SOURCE_SKIP,
    OpenAIFaithJudge,
    check_summary,
    render_page,
)
from rsi_eval.self_check import EvalContext
from rsi_eval.semantic_judgment import OpenAIEmbedder, resolve_embedding_model


@function_tool
async def source_faithfulness(ctx: RunContextWrapper[EvalContext], source_file: str) -> str:
    """Check every summary of one source against the source itself, sentence by sentence.

    Use it for every source (the self-check asks for it). Returns JSON per summary: the faithfulness score (0 to
    1: 1 = every sentence is supported by the source), how many sentences are
    supported, partly supported, contradicted or not in the source, and each
    unfaithful sentence with what is wrong and the source passage. This is the
    check for hallucination and misstatement; semantic judgment only compares
    runs with each other. The page is written to output/.

    Args:
        source_file: The source's file name, as find_evaluation_cases lists it.
    """
    state = ctx.context
    inv = state.inventory
    names = inv.suggested_pairs.get(source_file)
    source_text = inv.source_text(source_file)
    if names is None or not source_text:
        return f"Unknown or unreadable source '{source_file}'."
    if state.semantic_embedder is None:
        model = resolve_embedding_model()
        if model is None:
            return "No embedding model is configured (OPENAI_EMBEDDING_MODEL), so the source cannot be searched."
        state.semantic_embedder = OpenAIEmbedder(model)
    if state.faithfulness_judge is None:
        from agents.models import get_default_model

        state.faithfulness_judge = OpenAIFaithJudge(getattr(state.semantic_judge, "model", None)
                                                    or get_default_model(),
                                                    effort=os.getenv("OPENAI_REASONING_EFFORT") or None)
    pattern = state.citation_config.citation if state.citation_config else None
    banners = state.rubric.calibration.source_banners if state.rubric and state.rubric.calibration else None
    skip = SOURCE_SKIP + tuple(banners.patterns if banners else ())
    state.say(f"checking {len(names)} summaries of {source_file} against the source")
    reports = []
    for i, name in enumerate(names, 1):
        s = next(x for x in inv.summaries if x.rel == name)
        if s.text:
            label = f"Run{s.run}" if s.run is not None else f"Summary{i}"
            reports.append(await check_summary(source_file, name, label, s.text, source_text,
                                               state.semantic_embedder, state.faithfulness_judge, pattern,
                                               skip=skip))
    if not reports:
        return f"'{source_file}' has no readable summaries."
    page = page_name(source_file, [r.run for r in reports], prefix="source_faithfulness")
    for r in reports:
        r.page = page
    if state.workspace_root is not None:
        out = state.workspace_root / "output"
        out.mkdir(parents=True, exist_ok=True)
        html_to_docx(render_page(reports), out / page)
    state.faithfulness_results[source_file] = reports
    return json.dumps({
        "source_file": source_file,
        "summaries": [{
            "run": r.run, "summary_file": r.summary_file, "faithfulness_score": r.score, "counts": r.counts,
            "grounding_error_rate": r.grounding_error_rate, "contradiction_rate": r.contradiction_rate,
            "unsupported_rate": r.unsupported_rate,
            "unfaithful": [{"n": c.n, "sentence": c.sentence, "verdict": c.label, "what_is_wrong": c.note,
                            "source_passage": r.passages.get((c.evidence or c.retrieved)[0], "")}
                           for c in r.unfaithful],
            "partly_supported": [{"n": c.n, "sentence": c.sentence, "what_is_wrong": c.note}
                                 for c in r.claims if c.label == "partial"],
            "errors": r.errors,
        } for r in reports],
        "page": f"output/{page}",
    }, indent=1, ensure_ascii=False)
