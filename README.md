# RSIEvaluator: a recursive self-improvement evaluation agent for summaries

RSIEvaluator is **one autonomous agent** built on the
[OpenAI Agents SDK](https://github.com/openai/openai-agents-python). You give it
a folder of source documents and a folder of their summaries. It evaluates each
summary against its source and, when a source has several runs (`Run1_summary`,
`Run2_summary`, ...), it compares the runs with each other. It also gets better
at the job over time.

It is an agent, not a workflow: there is no fixed sequence of steps. The agent
is given a goal, a workspace, tools and skills, and it plans its own work,
decides what to read and which tools or skills to use, and decides when its
evaluation is ready.

## Quick start

```bash
uv sync --extra dev            # or: pip install -e ".[dev]"
export OPENAI_API_KEY=sk-...
uv run rsi-eval --source examples/sample/sources --summaries examples/sample/summaries
```

Reports are written to `output/` as JSON and Markdown.

| Option | What it does |
| --- | --- |
| `--source`, `--summaries` | The two input folders (required) |
| `--output` | Where reports go (default `output/`) |
| `--refine` | Let the agent write an improved summary as the next run |
| `--model` | Model name (default: the Agents SDK default) |
| `--state` | Where the agent keeps its memory between runs (default `.rsi_state/`) |
| `--no-memory` | Run without reading or updating memory |
| `--tools`, `--skills` | Tool and skill folders (default `tools/`, `skills/`) |
| `--max-turns`, `--max-self-check-rounds` | Limits on how long the agent may work |

## Inputs: any file type

Both folders can hold any mix of **PDF, DOCX, JSON, TXT, Markdown and HTML**.
Every file is converted to plain text before the agent sees it (the originals are
copied in too). For JSON, a `text`, `content`, `body`, `summary`, `source` or
`document` field is used if present; otherwise every string value is read.
Adding a format is one function in `src/rsi_eval/documents.py`:

```python
@extractor("pptx")
def _pptx(path: Path) -> str:
    ...
```

**Matching summaries to sources** is by file name, with the run number read from
the name: `contract.pdf` ← `contract_Run1_summary.docx`, `contract_Run2_summary.txt`.
If there is only one source, every summary is matched to it. The matching is
written to `inputs/inventory.json` as a *suggestion*; the agent checks it and can
override it, and files with no match are reported.

## How the agent works

```
                 ┌───────────────────────────── RSIEvaluator (one agent) ─────────────────────────────┐
 source folder ─▶│ workspace: inputs/ (originals + text + inventory.json), output/, memories/          │
 summary folder─▶│ tools: workspace shell + files, submit_evaluation, + anything in tools/             │─▶ output/*.json, *.md
                 │ skills: anything in skills/ (loaded only when the agent chooses to)                 │
 .rsi_state/ ───▶│ memory: lessons from earlier runs                                                    │─▶ .rsi_state/ (updated)
                 └──────────────────────────────────────────────────────────────────────────────────────┘
```

Each run uses a fresh local sandbox workspace (the SDK's `SandboxAgent` with the
`UnixLocalSandboxClient`), so the agent can read and work through files freely
without touching your originals.

### Where the recursive self-improvement happens

1. **Inside a run: self-critique and a self-check gate.** The agent critiques and
   revises its own draft, then submits it with `submit_evaluation`. That tool
   checks the report against the real files: every quoted piece of evidence must
   actually appear in the summary or source, every summary must be accounted
   for, sources with several runs must have run comparisons and a trend, and
   scores must be 1–5. If anything fails, the agent gets the list of problems,
   fixes them and resubmits. It must act through tools on every turn, so the
   only way to finish is a submission that passes (or reaching
   `--max-self-check-rounds`, in which case the leftover problems are shown in
   the report).
2. **Across runs: memory.** The SDK's sandbox `Memory` capability turns each
   run into lessons (mistakes caught, recurring summary weaknesses, quirks in
   your files) and shows them to the agent at the start of the next run. Memory
   lives in `.rsi_state/memories/`. The agent's own `lessons` and the self-check
   history of every run are also appended to `.rsi_state/lessons.jsonl`.
3. **Summaries (optional, `--refine`).** The agent writes an improved summary as
   the next run (e.g. `contract_Run3_summary.md` in `output/refined/`) and
   evaluates it too.
4. **Phase two (planned).** Tune the evaluator itself: let it propose edits to its
   skills and check them against human-labelled examples, using the history in
   `lessons.jsonl`.

## The report

For every source: scores per run (faithfulness, coverage, coherence,
conciseness, fluency, each 1–5 with a reason), a verdict (`pass`,
`needs_improvement`, `fail`), issues with exact quotes from the summary and the
source, and for sources with several runs, pairwise comparisons (`equivalent`,
`minor_differences` or `materially_different`, with shared points, points only in
one run, contradictions and which run is better) plus the trend across runs.
The schema is in `src/rsi_eval/report.py`.

## Adding tools

`tools/` starts empty. Put a Python file in it and every Agents SDK tool defined
in that file is given to the agent automatically; no other code changes:

```python
# tools/word_count.py
from agents import function_tool

@function_tool
def word_count(text: str) -> int:
    """Count the words in a text."""
    return len(text.split())
```

To export only some of a file's tools, define `TOOLS = [...]`. Files starting
with `_` are ignored. Two tools with the same name are an error.

## Adding skills

`skills/` starts empty. Add a folder with a `SKILL.md` and the agent can use it:

```
skills/
  faithfulness-check/
    SKILL.md          # front matter: name, description; then the procedure
    rubric.md         # optional supporting files
```

```markdown
---
name: faithfulness-check
description: Use when checking whether every claim in a summary is supported by the source.
---
1. Split the summary into single claims...
```

The agent sees the list of skills and loads one only when it decides to use it.

## Project layout

```
src/rsi_eval/
  agent.py         the agent: instructions, tools, skills, memory, finish rule
  instructions.py  the agent's goal and quality bar (not a step-by-step script)
  self_check.py    submit_evaluation and the checks it runs
  report.py        the report schema
  documents.py     file-to-text extractors
  inventory.py     scans the folders and suggests summary/source pairs
  discovery.py     loads tools/ and skills/
  runner.py        builds the workspace, runs the agent, saves outputs and memory
  render.py        Markdown report
  cli.py           rsi-eval command
tools/             your tools (empty)
skills/            your skills (empty)
examples/sample/   two sources, three summaries (Run2 of the solar report has errors)
tests/             offline tests, including a full agent run with a scripted model
```

## Tests

```bash
uv run pytest
```

The tests need no API key. `tests/test_agent_run.py` runs the real agent loop
and sandbox with a scripted model that first submits a report with an invented
quote, gets rejected, and then submits a corrected one.

## Notes

- The local sandbox gives the agent a shell in a temporary folder. On Linux it
  is not an OS-level jail; for untrusted inputs, switch to the SDK's Docker
  sandbox client.
- Scanned (image-only) PDFs have no text layer; they are reported as unreadable
  until an OCR extractor is added.
