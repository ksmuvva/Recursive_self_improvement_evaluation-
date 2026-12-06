"""RSIEvaluator: a recursive self-improvement evaluation agent for summaries."""

from .agent import AgentOptions, build_agent
from .report import EvaluationReport
from .runner import RunSettings, run_evaluation

__all__ = ["AgentOptions", "EvaluationReport", "RunSettings", "build_agent", "run_evaluation"]
