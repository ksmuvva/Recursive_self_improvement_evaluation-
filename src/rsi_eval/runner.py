"""Set up the agent's workspace, run the agent, and save what it produced."""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from agents import Runner
from agents.run import RunConfig

from .docx_report import html_to_docx
from .agent import AgentOptions, build_local_agent, build_sandbox_agent, resolve_mode
from .citations import load_citation_config
from .commentary import Commentary
from .inventory import Inventory, build_inventory
from .local_mode import recent_lessons
from .render import render_markdown
from .render_html import render_html
from .report import EvaluationReport, unreliable_runs
from .rubric import load_rubric
from .self_check import EvalContext
from .workspace import EMPTY_DIRS, MEMORIES_DIR, workspace_files, write_workspace


@dataclass
class RunSettings:
    source_dir: Path
    summary_dir: Path
    output_dir: Path = Path("output")
    state_dir: Path = Path(".rsi_state")  # the agent's memory between runs
    max_turns: int = 60
    max_self_check_rounds: int = 5


@dataclass
class RunOutcome:
    report: EvaluationReport
    report_json: Path
    report_md: Path
    attempts: int
    unresolved: list[str]
    report_html: Path | None = None


def build_manifest(inv: Inventory, settings: RunSettings, with_memory: bool):
    """The sandbox-mode workspace, as an SDK manifest."""
    from agents.sandbox import Manifest
    from agents.sandbox.entries import Dir, File

    entries: dict = {
        rel: File(content=content)
        for rel, content in workspace_files(inv, settings.state_dir, with_memory).items()
    }
    entries.update({rel: Dir() for rel in EMPTY_DIRS})
    return Manifest(entries=entries)


def _set_up_tool_choice(context: EvalContext, options: AgentOptions) -> None:
    """Record which tools the user chose for this run, for the self-check and the reports.

    With summary scoring left out, the report lists the summaries without scoring them.
    """
    from .discovery import load_tools
    from .tool_choice import SCORING_TOOL, choosable

    names = [t.name for t in load_tools(options.tools_dir)] + [t.name for t in options.extra_tools]
    context.not_chosen = tuple(options.not_chosen)
    context.chosen = tuple(n for n in choosable(names) if n not in options.not_chosen)
    context.scoring_required = SCORING_TOOL not in options.not_chosen


def _set_up_citations(context: EvalContext, options: AgentOptions) -> None:
    """Load the citation format, and the judging model for the citation tools that are in use."""
    from .discovery import load_tools

    context.citation_config = load_citation_config(options.citations_path)
    names = {t.name for t in load_tools(options.tools_dir)} | {t.name for t in options.extra_tools}
    names -= options.skip_tools  # a tool the user left out of this run is not asked for
    context.citations_required = context.citation_config is not None and "citation_precision" in names
    context.consistency_required = "citation_consistency" in names
    if not (context.citations_required or context.consistency_required):
        return
    from agents.models import get_default_model

    from .citation_consistency import OpenAIConsistencyJudge
    from .citation_judge import OpenAICitationJudge

    model = options.citation_model or (options.model if isinstance(options.model, str) else None)
    model = (model or get_default_model()).removeprefix("openai/")  # "openai/x" was the old DSPy spelling
    effort = options.citation_reasoning
    if context.citations_required and context.citation_judge is None:
        context.citation_judge = OpenAICitationJudge(model, effort=effort)
    if context.consistency_required and context.consistency_judge is None:
        context.consistency_judge = OpenAIConsistencyJudge(model, effort=effort)


def _set_up_semantic(context: EvalContext, options: AgentOptions) -> AgentOptions:
    """Load the settings and the models when the semantic_judgment tool is in use.

    The tool runs only when an embedding model is configured (OPENAI_EMBEDDING_MODEL
    in .env, or --embedding-model). Without one it is taken away from the agent, the
    self-check stops asking for it, and the reports say it did not run. Not an error.

    The chat model that gives the verdict for each sentence is the agent's own model
    (--model, else the Agents SDK default). ``"judge": false`` in the settings turns
    it off; the verdicts then come from the embeddings alone.
    """
    import os

    from agents.models import get_default_model

    from . import semantic_judgment
    from .discovery import load_tools
    from .semantic_judgment import (
        SKIPPED_NO_MODEL,
        load_semantic_config,
        resolve_embedding_model,
    )

    names = {t.name for t in load_tools(options.tools_dir)} | {t.name for t in options.extra_tools}
    names -= options.skip_tools  # a tool the user left out of this run is not asked for
    if "semantic_judgment" not in names:
        context.semantic_required = False
        return options
    model = resolve_embedding_model(options.embedding_model)
    if model is None and context.semantic_embedder is None:
        context.semantic_required = False
        context.semantic_skipped = SKIPPED_NO_MODEL
        return replace(options, skip_tools=options.skip_tools | {"semantic_judgment"})
    context.semantic_required = True
    context.semantic_config = context.semantic_config or load_semantic_config(options.semantic_config_path)
    if model:
        context.semantic_config.model = model
    if context.semantic_embedder is None:
        context.semantic_embedder = semantic_judgment.OpenAIEmbedder(model)
    if context.semantic_judge is None and context.semantic_config.judge:
        chat_model = options.model if isinstance(options.model, str) and options.model else get_default_model()
        context.semantic_judge = semantic_judgment.OpenAIJudge(
            chat_model, effort=os.getenv("OPENAI_REASONING_EFFORT") or None)
    return options


def _set_up_faithfulness(context: EvalContext, options: AgentOptions) -> AgentOptions:
    """Load the models when the source_faithfulness tool is in use, and make the self-check ask for it.

    Without this the agent could leave the tool out and still have its report accepted, so the
    tool ran on some runs and not on others. Like semantic judgment it needs an embedding model
    (OPENAI_EMBEDDING_MODEL in .env, or --embedding-model), to find the source passages for each
    sentence. Without one it is taken away from the agent, the self-check does not ask for it,
    and the reports say it did not run. Not an error.

    The chat model that gives the verdict for each sentence is the agent's own model.
    """
    import os

    from agents.models import get_default_model

    from . import faithfulness, semantic_judgment
    from .discovery import load_tools

    names = {t.name for t in load_tools(options.tools_dir)} | {t.name for t in options.extra_tools}
    names -= options.skip_tools  # a tool the user left out of this run is not asked for
    if "source_faithfulness" not in names:
        context.faithfulness_required = False
        return options
    model = semantic_judgment.resolve_embedding_model(options.embedding_model)
    if model is None and context.semantic_embedder is None:
        context.faithfulness_required = False
        context.faithfulness_skipped = faithfulness.SKIPPED_NO_MODEL
        return replace(options, skip_tools=options.skip_tools | {"source_faithfulness"})
    context.faithfulness_required = True
    if context.semantic_embedder is None:  # semantic judgment is not in this run, so nothing made it yet
        context.semantic_embedder = semantic_judgment.OpenAIEmbedder(model)
    if context.faithfulness_judge is None:
        chat_model = options.model if isinstance(options.model, str) and options.model else get_default_model()
        context.faithfulness_judge = faithfulness.OpenAIFaithJudge(
            chat_model, effort=os.getenv("OPENAI_REASONING_EFFORT") or None)
    return options


def unreadable_message(not_evaluated: dict[str, tuple[str, list[str]]]) -> str:
    lines = [("Stopped before scoring: these source files look unreadable, so their summaries "
              "would be judged against the wrong text.")]
    for src, (why, summaries) in not_evaluated.items():
        lines.append(f"- {src}: {why}. Summaries not scored: {', '.join(summaries) or 'none'}.")
    lines.append("Check the files (or how this format is read) and run again.")
    return "\n".join(lines)


def _kickoff_message(inv: Inventory) -> str:
    n_src, n_sum = len(inv.sources), len(inv.summaries)
    return (
        f"There are {n_src} source document(s) and {n_sum} summary file(s) in your workspace. "
        "Evaluate them and submit your report."
    )


async def _run_streamed(agent, inv: Inventory, context: EvalContext, max_turns: int, run_config: RunConfig):
    """Run the agent with streaming, so each step can be narrated as it happens."""
    result = Runner.run_streamed(agent, _kickoff_message(inv), context=context,
                                 max_turns=max_turns, run_config=run_config)
    commentary = context.commentary
    async for event in result.stream_events():
        if commentary is not None:
            commentary.on_event(event)
    return result


async def run_evaluation(settings: RunSettings, options: AgentOptions,
                         commentary: Commentary | None = None) -> RunOutcome:
    inv = build_inventory(settings.source_dir, settings.summary_dir)
    if not inv.sources:
        raise SystemExit(f"No supported source files found in {settings.source_dir}")
    if not inv.summaries:
        raise SystemExit(f"No supported summary files found in {settings.summary_dir}")
    not_evaluated = {src: (why, inv.suggested_pairs.get(src, [])) for src, why in inv.unreadable_sources.items()}
    if not_evaluated:
        inv = inv.excluding(set(not_evaluated))
        if not inv.sources or not inv.summaries:
            raise SystemExit(unreadable_message(not_evaluated))

    options = replace(options, state_dir=settings.state_dir)
    context = EvalContext(
        inventory=inv,
        rubric=load_rubric(options.rubric_path),
        max_rounds=settings.max_self_check_rounds,
        refine=options.refine,
        skills_dir=options.skills_dir,
        scorer_model=options.model,
        not_evaluated=not_evaluated,
        commentary=commentary,
        # The scorers inside score_summary get the same lessons the agent gets, so what
        # earlier runs learned can change how summaries are scored, not only how the agent works.
        lessons=recent_lessons(settings.state_dir) if options.memory else [],
    )
    _set_up_tool_choice(context, options)
    _set_up_citations(context, options)
    options = _set_up_semantic(context, options)
    options = _set_up_faithfulness(context, options)
    if options.on_rate_limit is None:  # a wait for the model's rate limit is said in the commentary
        options = replace(options, on_rate_limit=context.say)
    if commentary is not None:
        commentary.say(f"Starting: {len(inv.sources)} source(s), {len(inv.summaries)} summary file(s)")
    if resolve_mode(options.mode) == "local":
        report = await _run_local(inv, settings, options, context)
    else:
        report = await _run_sandbox(inv, settings, options, context)
    return _save(report, context, settings)


async def _run_local(
    inv: Inventory, settings: RunSettings, options: AgentOptions, context: EvalContext
) -> EvaluationReport:
    agent = build_local_agent(options)
    with tempfile.TemporaryDirectory(prefix="rsi-eval-") as tmp:
        workspace = Path(tmp)
        write_workspace(workspace, workspace_files(inv, settings.state_dir, with_sdk_memory=False))
        context.workspace_root = workspace
        result = await _run_streamed(agent, inv, context, settings.max_turns,
                                     RunConfig(workflow_name="RSIEvaluator"))
        _collect(workspace, settings, keep_memory=False)
    return result.final_output


async def _run_sandbox(
    inv: Inventory, settings: RunSettings, options: AgentOptions, context: EvalContext
) -> EvaluationReport:
    from agents.sandbox import SandboxRunConfig
    from agents.sandbox.sandboxes.unix_local import UnixLocalSandboxClient

    manifest = build_manifest(inv, settings, with_memory=options.memory)
    agent = build_sandbox_agent(options, manifest)
    client = UnixLocalSandboxClient()
    sandbox = await client.create(manifest=manifest)
    workspace = Path(sandbox.state.manifest.root)
    context.workspace_root = workspace
    try:
        # Memory is extracted and consolidated when the sandbox session closes,
        # so collect artifacts after the `async with` block, before deleting it.
        async with sandbox:
            result = await _run_streamed(
                agent, inv, context, settings.max_turns,
                RunConfig(sandbox=SandboxRunConfig(session=sandbox), workflow_name="RSIEvaluator"),
            )
        # Memory from a run whose report never passed the self-check is not kept.
        _collect(workspace, settings, keep_memory=options.memory and context.trusted)
    finally:
        await client.delete(sandbox)
    return result.final_output


def _collect(workspace: Path, settings: RunSettings, keep_memory: bool) -> None:
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    for page in (workspace / "output").glob("*.docx"):  # reports the agent wrote with write_html_report
        shutil.copy2(page, settings.output_dir / page.name)
    refined = workspace / "output" / "refined"
    if refined.is_dir() and any(refined.iterdir()):
        shutil.copytree(refined, settings.output_dir / "refined", dirs_exist_ok=True)
    memories = workspace / MEMORIES_DIR
    if keep_memory and memories.is_dir():
        shutil.copytree(memories, settings.state_dir / MEMORIES_DIR, dirs_exist_ok=True)


def _save(report: EvaluationReport, ctx: EvalContext, settings: RunSettings) -> RunOutcome:
    out = settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    unreliable = unreliable_runs(report, ctx.unresolved)
    payload = {
        "generated_at": stamp,
        # complete: every check passed. incomplete: some verdicts rest on a report
        # that never passed the self-check, or some sources could not be read.
        "status": "complete" if ctx.trusted else "incomplete",
        "unreliable_runs": [{"source_file": s, "summary_file": r} for s, r in sorted(unreliable)],
        "not_evaluated": [{"source_file": s, "reason": why, "summaries": sums}
                          for s, (why, sums) in ctx.not_evaluated.items()],
        "citation_precision": [r.model_dump() for r in ctx.citation_results.values()],
        "citation_consistency": [r.model_dump() for r in ctx.consistency_results.values()],
        "semantic_judgment": [r.model_dump() for r in ctx.semantic_results.values()],
        "semantic_judgment_skipped": ctx.semantic_skipped,
        "source_faithfulness": [r.model_dump() for rs in ctx.faithfulness_results.values() for r in rs],
        "source_faithfulness_skipped": ctx.faithfulness_skipped,
        "tools": {"chosen": list(ctx.chosen), "not_chosen": list(ctx.not_chosen)},
        "self_check": {
            "attempts": ctx.attempts,
            "problems_per_attempt": ctx.history,
            "unresolved": ctx.unresolved,
        },
        "report": report.model_dump(),
    }
    json_path = out / f"evaluation_{stamp}.json"
    md_path = out / f"evaluation_{stamp}.md"
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report, ctx), encoding="utf-8")
    html_path = html_to_docx(
        render_html(report, ctx.rubric, attempts=ctx.attempts, unresolved=ctx.unresolved,
                    not_evaluated=ctx.not_evaluated, citations=list(ctx.citation_results.values()),
                    consistency=list(ctx.consistency_results.values()),
                    semantic=list(ctx.semantic_results.values()),
                    semantic_skipped=ctx.semantic_skipped,
                    faithfulness=[r for rs in ctx.faithfulness_results.values() for r in rs],
                    faithfulness_skipped=ctx.faithfulness_skipped,
                    chosen=ctx.chosen, not_chosen=ctx.not_chosen),
        out / f"evaluation_{stamp}.docx")

    # Keep every run's lessons and self-check history: the raw material for
    # phase two (tuning the evaluator against labelled examples). Lessons from a
    # run that is not trusted (unreadable input, or a report that never passed the
    # self-check) are kept for the record but never shown to later runs.
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    with (settings.state_dir / "lessons.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": stamp, "lessons": report.lessons, "trusted": ctx.trusted,
                             "self_check_attempts": ctx.attempts,
                             "unresolved": ctx.unresolved}) + "\n")

    return RunOutcome(report, json_path, md_path, ctx.attempts, ctx.unresolved, html_path)


__all__ = ["RunSettings", "RunOutcome", "run_evaluation", "build_manifest"]
