"""Build the RSIEvaluator agent: one autonomous agent, its tools, skills and memory.

There is one agent with two ways to run it:

- ``sandbox`` (Mac and Linux): an SDK ``SandboxAgent`` with a shell and filesystem
  in a temporary local workspace, SDK skills and SDK memory.
- ``local`` (Windows): a plain SDK ``Agent`` with file tools on a temporary
  folder, a ``load_skill`` tool, and lessons from earlier runs in its instructions.

Both get the same goal, workspace layout, user tools, skills and self-check, and
both finish the same way: only through a submission that passes the self-check.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from agents import Agent, ModelSettings, Tool
from openai.types.shared import Reasoning

from .discovery import load_tools, skill_index
from .instructions import build_instructions
from .rate_limit import rate_limit_retry
from .report import EvaluationReport
from .citations import DEFAULT_CITATION_CONFIG
from .rubric import DEFAULT_RUBRIC, load_rubric
from .self_check import EvalContext, finish_when_accepted, submit_evaluation
from .semantic_judgment import DEFAULT_SEMANTIC_CONFIG

AGENT_NAME = "RSIEvaluator"

Mode = Literal["auto", "sandbox", "local"]

MEMORY_FOCUS = """\
Remember what makes this agent a better summary evaluator next time: evaluation
mistakes it caught or was corrected on (e.g. quotes that did not match, missed
omissions, inconsistent scoring), recurring weaknesses in the summaries it saw,
and file-format or pairing quirks in the user's folders. Skip one-off details
about a specific document's content.
"""


@dataclass
class AgentOptions:
    tools_dir: Path = Path("tools")
    skills_dir: Path = Path("skills")
    state_dir: Path = Path(".rsi_state")
    model: str | None = None  # None = the Agents SDK default model
    refine: bool = False
    memory: bool = True
    mode: Mode = "auto"
    rubric_path: Path | None = DEFAULT_RUBRIC
    citations_path: Path | None = DEFAULT_CITATION_CONFIG  # citation format for citation_precision
    citation_model: str | None = None  # None = the agent's model
    citation_reasoning: str | None = "high"  # reasoning effort for the citation judge
    semantic_config_path: Path | None = DEFAULT_SEMANTIC_CONFIG  # bands and model for semantic_judgment
    embedding_model: str | None = None  # None = OPENAI_EMBEDDING_MODEL; neither set = semantic_judgment is off
    skip_tools: frozenset[str] = frozenset()  # tools in tools/ that are switched off for this run
    not_chosen: tuple[str, ...] = ()  # the tools the user left out of this run (see tool_choice.py)
    reasoning_summaries: bool = False  # ask the model for reasoning summaries (shown in the commentary)
    on_rate_limit: Callable[[str], None] | None = None  # told when the agent waits for the model's rate limit
    extra_tools: list[Tool] = field(default_factory=list)
    extra_instructions: str = ""


def resolve_mode(mode: Mode, platform: str = sys.platform) -> Literal["sandbox", "local"]:
    """``auto`` picks the sandbox on Mac and Linux and local mode on Windows."""
    if mode != "auto":
        return mode
    return "local" if platform.startswith(("win", "cygwin", "msys")) else "sandbox"


def _reasoning(options: AgentOptions):
    """Ask for reasoning summaries, keeping the SDK's usual effort for the model.

    OpenAI never returns a model's raw chain of thought; with this on, reasoning
    models return a short summary of it, which the commentary prints. Some
    accounts need a verified organization for summaries, so it is opt-in.
    """
    from agents.models import get_default_model
    from agents.models.default_models import get_default_model_settings
    from openai.types.shared import Reasoning

    name = options.model if isinstance(options.model, str) and options.model else get_default_model()
    base = get_default_model_settings(name).reasoning
    effort = os.getenv("OPENAI_REASONING_EFFORT") or (
        base.effort if base is not None and base.effort not in (None, "none") else "low")
    return Reasoning(effort=effort, summary="auto")


def _common_kwargs(options: AgentOptions, mode_tools: list[Tool], instructions: str) -> dict:
    kwargs = dict(
        name=AGENT_NAME,
        instructions=instructions + options.extra_instructions,
        tools=[submit_evaluation, *mode_tools,
               *(t for t in load_tools(options.tools_dir) if t.name not in options.skip_tools),
               *options.extra_tools],
        output_type=EvaluationReport,
        # The agent must act through tools on every turn, so the only way to finish is a
        # submission that passes the self-check (or the round limit). The agent decides
        # everything else: what to read, which tools and skills to use, and when to submit.
        tool_use_behavior=finish_when_accepted,
        model_settings=ModelSettings(
            tool_choice="required",
            parallel_tool_calls=False,
            # Explicit settings replace the SDK's per-model defaults, so reasoning is opt-in here.
            reasoning=_reasoning(options) if options.reasoning_summaries else (
                Reasoning(effort=effort) if (effort := os.getenv("OPENAI_REASONING_EFFORT")) else None),
            # A rate-limit reply from the provider costs a wait, not the run (see rate_limit.py).
            retry=rate_limit_retry(options.on_rate_limit),
        ),
        reset_tool_choice=False,
    )
    if options.model:
        kwargs["model"] = options.model
    return kwargs


def build_local_agent(options: AgentOptions) -> Agent[EvalContext]:
    from .local_mode import local_tools, recent_lessons

    instructions = build_instructions(
        options.refine,
        rubric=load_rubric(options.rubric_path),
        local=True,
        skills=skill_index(options.skills_dir),
        lessons=recent_lessons(options.state_dir) if options.memory else [],
        not_chosen=options.not_chosen,
    )
    return Agent[EvalContext](
        **_common_kwargs(options, local_tools(options.skills_dir), instructions)
    )


def build_sandbox_agent(options: AgentOptions, manifest=None):
    from agents.sandbox import SandboxAgent
    from agents.sandbox.capabilities import Compaction, Filesystem, Memory, Shell
    from agents.sandbox.config import MemoryGenerateConfig

    from .discovery import skills_capability

    capabilities = [Filesystem(), Shell(), Compaction()]
    skills = skills_capability(options.skills_dir)
    if skills is not None:
        capabilities.append(skills)
    if options.memory:
        capabilities.append(Memory(generate=MemoryGenerateConfig(extra_prompt=MEMORY_FOCUS)))

    return SandboxAgent[EvalContext](
        **_common_kwargs(
            options, [], build_instructions(options.refine, rubric=load_rubric(options.rubric_path),
                                            not_chosen=options.not_chosen)
        ),
        capabilities=capabilities,
        default_manifest=manifest,
    )


def build_agent(options: AgentOptions, manifest=None):
    if resolve_mode(options.mode) == "local":
        return build_local_agent(options)
    return build_sandbox_agent(options, manifest)
