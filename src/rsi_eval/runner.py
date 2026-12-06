"""Set up the agent's workspace, run the agent, and save what it produced."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from agents import Runner
from agents.run import RunConfig
from agents.sandbox import Manifest, SandboxRunConfig
from agents.sandbox.entries import Dir, File
from agents.sandbox.sandboxes.unix_local import UnixLocalSandboxClient

from .agent import AgentOptions, build_agent
from .inventory import Inventory, build_inventory, text_path_for
from .render import render_markdown
from .report import EvaluationReport
from .self_check import EvalContext

MEMORIES_DIR = "memories"


@dataclass
class RunSettings:
    source_dir: Path
    summary_dir: Path
    output_dir: Path = Path("output")
    state_dir: Path = Path(".rsi_state")  # the agent's memory between runs
    max_turns: int = 60
    max_self_check_rounds: int = 3


@dataclass
class RunOutcome:
    report: EvaluationReport
    report_json: Path
    report_md: Path
    attempts: int
    unresolved: list[str]


def build_manifest(inv: Inventory, settings: RunSettings, with_memory: bool) -> Manifest:
    # Files are copied in as bytes rather than mounted, so the user's folders can live
    # anywhere on disk and the agent can never change the originals.
    entries: dict = {
        "inputs/inventory.json": File(content=json.dumps(inv.to_json(), indent=2).encode()),
        "output/refined": Dir(),
    }
    for kind, files in (("sources", inv.sources), ("summaries", inv.summaries)):
        for f in files:
            entries[f"inputs/{kind}/{f.rel}"] = File(content=f.path.read_bytes())
            text = f.text if f.text else f"[could not read this file: {f.error}]"
            entries[f"inputs/text/{kind}/{text_path_for(f.rel)}"] = File(content=text.encode())
    memories = settings.state_dir / MEMORIES_DIR
    if with_memory and memories.is_dir():
        for path in sorted(p for p in memories.rglob("*") if p.is_file()):
            rel = path.relative_to(memories).as_posix()
            entries[f"{MEMORIES_DIR}/{rel}"] = File(content=path.read_bytes())
    return Manifest(entries=entries)


def _kickoff_message(inv: Inventory) -> str:
    n_src, n_sum = len(inv.sources), len(inv.summaries)
    return (
        f"There are {n_src} source document(s) and {n_sum} summary file(s) in your workspace. "
        "Evaluate them and submit your report."
    )


async def run_evaluation(settings: RunSettings, options: AgentOptions) -> RunOutcome:
    inv = build_inventory(settings.source_dir, settings.summary_dir)
    if not inv.sources:
        raise SystemExit(f"No supported source files found in {settings.source_dir}")
    if not inv.summaries:
        raise SystemExit(f"No supported summary files found in {settings.summary_dir}")

    manifest = build_manifest(inv, settings, with_memory=options.memory)
    agent = build_agent(options, manifest)
    context = EvalContext(
        inventory=inv, max_rounds=settings.max_self_check_rounds, refine=options.refine
    )

    client = UnixLocalSandboxClient()
    sandbox = await client.create(manifest=manifest)
    workspace = Path(sandbox.state.manifest.root)
    context.workspace_root = workspace
    try:
        # Memory is extracted and consolidated when the sandbox session closes,
        # so collect artifacts after the `async with` block, before deleting it.
        async with sandbox:
            result = await Runner.run(
                agent,
                _kickoff_message(inv),
                context=context,
                max_turns=settings.max_turns,
                run_config=RunConfig(
                    sandbox=SandboxRunConfig(session=sandbox),
                    workflow_name="RSIEvaluator",
                ),
            )
        report: EvaluationReport = result.final_output
        _collect(workspace, settings, keep_memory=options.memory)
    finally:
        await client.delete(sandbox)

    return _save(report, context, settings)


def _collect(workspace: Path, settings: RunSettings, keep_memory: bool) -> None:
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
    payload = {
        "generated_at": stamp,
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

    # Keep every run's lessons and self-check history: the raw material for
    # phase two (tuning the evaluator against labelled examples).
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    with (settings.state_dir / "lessons.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": stamp, "lessons": report.lessons,
                             "self_check_attempts": ctx.attempts,
                             "unresolved": ctx.unresolved}) + "\n")

    return RunOutcome(report, json_path, md_path, ctx.attempts, ctx.unresolved)


__all__ = ["RunSettings", "RunOutcome", "run_evaluation", "build_manifest"]
