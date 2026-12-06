"""Build the RSIEvaluator agent: one autonomous agent, its tools, skills and memory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from agents import ModelSettings, Tool
from agents.sandbox import Manifest, SandboxAgent
from agents.sandbox.capabilities import Capability, Compaction, Filesystem, Memory, Shell
from agents.sandbox.config import MemoryGenerateConfig

from .discovery import load_tools, skills_capability
from .instructions import build_instructions
from .report import EvaluationReport
from .self_check import EvalContext, finish_when_accepted, submit_evaluation

AGENT_NAME = "RSIEvaluator"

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
    model: str | None = None  # None = the Agents SDK default model
    refine: bool = False
    memory: bool = True
    extra_tools: list[Tool] = field(default_factory=list)
    extra_instructions: str = ""


def build_agent(options: AgentOptions, manifest: Manifest | None = None) -> SandboxAgent[EvalContext]:
    tools: list[Tool] = [submit_evaluation, *load_tools(options.tools_dir), *options.extra_tools]

    capabilities: list[Capability] = [Filesystem(), Shell(), Compaction()]
    skills = skills_capability(options.skills_dir)
    if skills is not None:
        capabilities.append(skills)
    if options.memory:
        capabilities.append(Memory(generate=MemoryGenerateConfig(extra_prompt=MEMORY_FOCUS)))

    kwargs = {}
    if options.model:
        kwargs["model"] = options.model

    return SandboxAgent[EvalContext](
        name=AGENT_NAME,
        instructions=build_instructions(options.refine) + options.extra_instructions,
        tools=tools,
        capabilities=capabilities,
        default_manifest=manifest,
        output_type=EvaluationReport,
        # The agent must act through tools on every turn, so the only way to finish is a
        # submission that passes the self-check (or the round limit). The agent decides
        # everything else: what to read, which tools and skills to use, and when to submit.
        tool_use_behavior=finish_when_accepted,
        model_settings=ModelSettings(tool_choice="required", parallel_tool_calls=False),
        reset_tool_choice=False,
        **kwargs,
    )
