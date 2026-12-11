"""Command line: ``rsi-eval --source <folder> --summaries <folder>``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .agent import AgentOptions, resolve_mode
from .commentary import Commentary
from .discovery import list_skills, load_tools
from .documents import supported_extensions
from .env import EMBEDDING_MODEL_ENV, load_env_file
from .rubric import DEFAULT_RUBRIC, load_rubric
from .runner import RunSettings, run_evaluation
from .semantic_judgment import resolve_embedding_model
from .tool_choice import ToolChoice, ask, choosable, choose, from_text


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rsi-eval",
        description="Evaluate summaries against their source documents, and compare runs.",
    )
    p.add_argument("--source", required=True, type=Path, help="Folder of source documents")
    p.add_argument("--summaries", required=True, type=Path, help="Folder of summaries (Run1_summary, ...)")
    p.add_argument("--output", type=Path, default=Path("output"), help="Where reports are written")
    p.add_argument("--state", type=Path, default=Path(".rsi_state"), help="The agent's memory between runs")
    p.add_argument("--tools", type=Path, default=Path("tools"), help="Folder of tool files")
    p.add_argument("--run-tools", default=None, metavar="CHOICE",
                   help="Which tools this run uses: 'all', or numbers or names from the list, e.g. "
                        "--run-tools 2,4. Without it you are asked at the start (0 = all tools, 1 = choose); "
                        "with no terminal to ask on, all tools run.")
    p.add_argument("--skills", type=Path, default=Path("skills"), help="Folder of skills (SKILL.md)")
    p.add_argument(
        "--rubric", type=Path, default=DEFAULT_RUBRIC,
        help="Scoring rubric JSON (default: rubric/sme_metrics.json, the SME metrics)",
    )
    p.add_argument("--model", default=None, help="Model name (default: the Agents SDK default)")
    p.add_argument("--refine", action="store_true", help="Let the agent write improved summaries")
    p.add_argument(
        "--mode", choices=["auto", "sandbox", "local"], default="auto",
        help="auto (default): sandbox on Mac/Linux, local on Windows. "
             "sandbox: SDK sandbox with a shell. local: plain agent with file tools.",
    )
    p.add_argument("--no-memory", action="store_true", help="Do not read or update memory")
    p.add_argument("--max-turns", type=int, default=60)
    p.add_argument("--max-self-check-rounds", type=int, default=5)
    p.add_argument("--citations", type=Path, default=Path("rubric") / "citations.json",
                   help="Citation format for the citation_precision tool")
    p.add_argument("--citation-model", default=None, help="Model that judges citations (default: --model)")
    p.add_argument("--citation-reasoning", default="high", choices=["low", "medium", "high"],
                   help="Reasoning effort for the citation judge")
    p.add_argument("--semantic-config", type=Path, default=Path("rubric") / "semantic_judgment.json",
                   help="Bands for the semantic_judgment tool")
    p.add_argument("--embedding-model", default=None,
                   help=f"Embedding model for semantic_judgment (default: {EMBEDDING_MODEL_ENV} in .env). "
                        "With neither set, semantic judgment does not run.")
    p.add_argument("--env-file", type=Path, default=Path(".env"),
                   help="Settings file read at start (default: .env). Variables already set in the shell win.")
    p.add_argument("--quiet", action="store_true", help="Do not show the live commentary while the agent works")
    p.add_argument("--show-reasoning", action="store_true",
                   help="Ask a reasoning model (gpt-5.x, o-series) for reasoning summaries and show them in the "
                        "commentary. Some OpenAI accounts need a verified organization for this.")
    return p


def semantic_status(tool_names: list[str], cli_model: str | None) -> str | None:
    """One line saying whether semantic judgment will run, and with which model."""
    if "semantic_judgment" not in tool_names:
        return None
    model = resolve_embedding_model(cli_model)
    if model is None:
        return (f"Semantic judgment: skipped ({EMBEDDING_MODEL_ENV} is not set in .env). "
                "Not an error; the report will say it did not run.")
    where = "--embedding-model" if (cli_model or "").strip() else EMBEDDING_MODEL_ENV
    return f"Semantic judgment: on, embedding model {model} (from {where})"


def tools_for_this_run(args: argparse.Namespace, tools: list) -> ToolChoice:
    """Which tools the agent gets: from ``--run-tools``, else asked on the terminal, else all.

    The question is only asked when someone can answer it. A run with no terminal (a
    script, a scheduled job) uses all tools.
    """
    names = [t.name for t in tools]
    can = choosable(names)
    chosen: list[str] | None = None
    if args.run_tools is not None:
        try:
            chosen = from_text(args.run_tools, can)
        except ValueError as exc:
            raise SystemExit(f"--run-tools: {exc}") from None
    elif can and sys.stdin is not None and sys.stdin.isatty():
        by_name = {t.name: t for t in tools}
        chosen = ask([(n, (by_name[n].description or "").strip().split("\n")[0]) for n in can])
    choice = choose(names, chosen)
    if choice.not_chosen:
        print(f"Tools for this run: {', '.join(choice.chosen)}")
        print(f"Not chosen: {', '.join(choice.not_chosen)}")
    return choice


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    load_env_file(args.env_file)
    for folder in (args.source, args.summaries):
        if not folder.is_dir():
            raise SystemExit(f"Not a folder: {folder}")

    tools = load_tools(args.tools)
    skills = list_skills(args.skills)
    print(f"Tools: {', '.join(t.name for t in tools) or '(none yet)'}")
    print(f"Skills: {', '.join(skills) or '(none yet)'}")
    rubric = load_rubric(args.rubric)
    if rubric is None:
        print(f"Rubric: not found at {args.rubric}; using the built-in default metrics")
    else:
        print(f"Rubric: {rubric.name} ({', '.join(rubric.metric_names)})")
    print(f"Mode: {resolve_mode(args.mode)}")
    print(f"Readable formats: {', '.join(supported_extensions())}")
    choice = tools_for_this_run(args, tools)
    status = semantic_status([t.name for t in tools if t.name not in choice.skip], args.embedding_model)
    if status:
        print(status)
    commentary = Commentary(enabled=not args.quiet)
    if not args.quiet:
        print("Live commentary below (--quiet turns it off). '->' = tool the agent calls, '<-' = what it returned.")

    outcome = asyncio.run(
        run_evaluation(
            RunSettings(
                source_dir=args.source,
                summary_dir=args.summaries,
                output_dir=args.output,
                state_dir=args.state,
                max_turns=args.max_turns,
                max_self_check_rounds=args.max_self_check_rounds,
            ),
            AgentOptions(
                tools_dir=args.tools,
                skills_dir=args.skills,
                model=args.model,
                refine=args.refine,
                memory=not args.no_memory,
                mode=args.mode,
                rubric_path=args.rubric,
                citations_path=args.citations,
                citation_model=args.citation_model,
                citation_reasoning=args.citation_reasoning,
                semantic_config_path=args.semantic_config,
                embedding_model=args.embedding_model,
                reasoning_summaries=args.show_reasoning,
                skip_tools=choice.skip,
                not_chosen=choice.not_chosen,
            ),
            commentary=commentary,
        )
    )
    print(f"Self-check submissions: {outcome.attempts}")
    if outcome.unresolved:
        print(f"Unresolved problems: {len(outcome.unresolved)} (see report)")
    print(f"Report: {outcome.report_md}")
    print(f"Word:   {outcome.report_html}")
    print(f"JSON:   {outcome.report_json}")


if __name__ == "__main__":
    main()
