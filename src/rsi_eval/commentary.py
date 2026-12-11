"""Live commentary: one short line on the terminal for each thing the agent does.

The agent runs with ``Runner.run_streamed`` and every stream event goes through
:meth:`Commentary.on_event`, which turns it into a line such as::

    [09:31:05] Thinking (model turn 3)...
    [09:31:06] -> score_summary: scoring Run1_summary.json against Source.json (all metrics)
    [09:31:09]    coherence: 4 (allowed 4 to 5)
    [09:31:20] <- score_summary: coherence 4, fluency 4, relevance 3, consistency 4; verdict fail

Where the text comes from, so nobody reads more into it than is there:

- "Thinking..." is printed when the model starts a new turn. It is not the
  model's reasoning: OpenAI does not return a model's raw chain of thought.
- "Reasoning summary: ..." lines are the model's own reasoning summaries. They
  appear only with ``--show-reasoning`` and a reasoning model.
- "->" lines are the tool or skill the agent chose, with its arguments.
- "<-" lines are what the tool returned, shortened.
- Indented lines come from inside a tool (for example each metric being scored).

Only ASCII is printed, so a Windows PowerShell console shows it as it is.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from datetime import datetime
from typing import Any, TextIO

MAX_CHARS = 160  # one line in a normal VS Code terminal


def clip(text: str, n: int = MAX_CHARS) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 3] + "..."


def _args(raw: Any) -> dict:
    value = raw.get("arguments") if isinstance(raw, dict) else getattr(raw, "arguments", None)
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _field(raw: Any, name: str) -> Any:
    return raw.get(name) if isinstance(raw, dict) else getattr(raw, name, None)


def _short(path: Any) -> str:
    return str(path or "").replace("\\", "/").rsplit("/", 1)[-1]


# --- what a tool call means --------------------------------------------------------------


def describe_call(name: str, args: dict) -> str:
    """The line for a tool call: the tool's name, then what it is for."""
    src, summ = _short(args.get("source_file")), _short(args.get("summary_file"))
    metrics = args.get("metrics")
    what = {
        "find_evaluation_cases": "finding the sources and their summary runs",
        "open_evaluation_case": f"opening {src}" + (f" ({', '.join(map(_short, args['summary_files']))})"
                                                     if args.get("summary_files") else " with all its runs"),
        "score_summary": f"scoring {summ} against {src} ("
                         + (", ".join(metrics) if metrics else "all metrics") + ")",
        "allowed_score_range": f"checking the allowed {args.get('criterion', '')} score for {summ}",
        "citation_precision": f"checking the citations in {summ}",
        "citation_consistency": f"comparing the citations across the runs of {src}",
        "semantic_judgment": f"comparing the meaning of the runs of {src} (embeddings)",
        "write_html_report": f"writing the Word report {args.get('file_name', '')}".rstrip(),
        "submit_evaluation": "submitting the report to the self-check",
        "load_skill": f"loading skill {args.get('name', '')}".rstrip(),
        "list_files": f"listing {args.get('path') or '.'}",
        "read_file": f"reading {args.get('path', '')}",
        "write_file": f"writing {args.get('path', '')}",
        "view_image": f"looking at {args.get('path', '')}",
    }.get(name)
    if name == "exec_command":  # the sandbox shell
        cmd = str(args.get("cmd", ""))
        if "SKILL.md" in cmd:
            skill = cmd.split("SKILL.md")[0].rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
            return f"-> exec_command: reading skill {skill}"
        what = f"$ {cmd}"
    if what is None:
        shown = ", ".join(f"{k}={clip(v, 40)}" for k, v in args.items() if k != "report")
        what = shown or "(no arguments)"
    return clip(f"-> {name}: {what}")


def _json(output: str) -> Any:
    try:
        return json.loads(output)
    except (TypeError, ValueError):
        return None


def describe_output(name: str, output: Any) -> str:
    """The line for what a tool returned, shortened to the part that matters."""
    text = output if isinstance(output, str) else str(output)
    data = _json(text)
    said = None
    if name == "submit_evaluation":
        if text.startswith("ACCEPTED_WITH"):
            said = "self-check: round limit reached, report kept with its open problems"
        elif text.startswith("ACCEPTED"):
            said = "self-check passed, report accepted"
        elif text.startswith("REJECTED"):
            n = sum(1 for line in text.splitlines() if line.startswith("- "))
            said = f"self-check rejected the report: {n} problem(s) to fix"
    elif name == "score_summary" and isinstance(data, dict) and "metrics" in data:
        parts = [f"{m} {(r.get('score') or {}).get('score', '?')}" for m, r in data["metrics"].items()]
        said = ", ".join(parts) + (f"; verdict {data['verdict']}" if data.get("verdict") else "")
    elif name == "find_evaluation_cases" and text:
        said = clip(text.splitlines()[0])
    elif name == "semantic_judgment" and isinstance(data, dict) and "pairs" in data:
        said = "; ".join(
            f"{p['runs']}: overall score {p['overall_score']:.2f} ({p['result']}), "
            + ", ".join(f"{len(v)} only in {k[len('only_in_'):]}" for k, v in p.items() if k.startswith("only_in_"))
            for p in data["pairs"])
    elif name == "allowed_score_range" and text:
        said = text.splitlines()[0]
    if said is None:
        if isinstance(data, dict):
            said = "returned " + ", ".join(list(data)[:6])
        else:
            first = next((line for line in text.splitlines() if line.strip()), "")
            said = first or "(no output)"
    return clip(f"<- {name}: {said}")


# --- the printer -----------------------------------------------------------------------


class Commentary:
    """Prints one line per agent event. ``enabled=False`` (``--quiet``) prints nothing."""

    def __init__(self, enabled: bool = True, stream: TextIO | None = None,
                 clock: Callable[[], datetime] = datetime.now):
        self.enabled = enabled
        self.stream = stream
        self.clock = clock
        self.turn = 0
        self._calls: dict[str, str] = {}  # call_id -> tool name, to name each output

    def say(self, text: str, indent: bool = False) -> None:
        if not self.enabled:
            return
        out = self.stream or sys.stdout
        line = f"[{self.clock():%H:%M:%S}] {'   ' if indent else ''}{text}"
        line = line.encode("ascii", "replace").decode("ascii")  # safe on any Windows console
        print(line, file=out, flush=True)

    def detail(self, text: str) -> None:
        """A line from inside a tool, indented under its call."""
        self.say(clip(text), indent=True)

    def on_event(self, event: Any) -> None:
        if not self.enabled:
            return
        try:
            line = self.describe(event)
        except Exception:  # noqa: BLE001 - commentary must never stop an evaluation
            line = None
        if line:
            self.say(line)

    def describe(self, event: Any) -> str | None:
        kind = getattr(event, "type", "")
        if kind == "raw_response_event":
            if getattr(event.data, "type", "") == "response.created":
                self.turn += 1
                return f"Thinking (model turn {self.turn})..."
            return None
        if kind == "agent_updated_stream_event":
            return f"Agent {event.new_agent.name} is running"
        if kind != "run_item_stream_event":
            return None
        item, raw = event.item, getattr(event.item, "raw_item", None)
        if event.name == "tool_called":
            name = str(_field(raw, "name") or _field(raw, "type") or "tool")
            call_id = _field(raw, "call_id")
            if call_id:
                self._calls[str(call_id)] = name
            return describe_call(name, _args(raw))
        if event.name == "tool_output":
            name = self._calls.get(str(_field(raw, "call_id")), "tool")
            return describe_output(name, getattr(item, "output", ""))
        if event.name == "reasoning_item_created":
            parts = [_field(s, "text") for s in (_field(raw, "summary") or [])]
            text = " ".join(p for p in parts if p)
            return clip(f"Reasoning summary: {text}") if text else None
        if event.name == "message_output_created":
            content = _field(raw, "content") or []
            text = " ".join(str(_field(c, "text") or "") for c in content)
            return clip(f"Agent says: {text}") if text.strip() else None
        return None


__all__ = ["Commentary", "describe_call", "describe_output", "clip"]
