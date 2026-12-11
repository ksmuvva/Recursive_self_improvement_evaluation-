# RSIEvaluator: design notes and details

The short install and run guide is in the [README](../README.md). This page keeps the longer notes.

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
cp .env.example .env           # PowerShell: Copy-Item .env.example .env ; then put your key in it
uv run rsi-eval --source examples/sample/sources --summaries examples/sample/summaries
```

`rsi-eval` reads `.env` at start (see `.env.example`). A variable already set in
the shell wins over the file. The settings it uses:

| Variable | What it does |
| --- | --- |
| `OPENAI_API_KEY` | Your OpenAI key (required) |
| `OPENAI_EMBEDDING_MODEL` | Embedding model for tool four, semantic judgment, e.g. `text-embedding-3-small`. **Not set = semantic judgment does not run.** That is not an error: the CLI prints one line saying it was skipped, and the Word, Markdown and JSON reports say it did not run. There is no default model. |
| `OPENAI_DEFAULT_MODEL` | The agent's model when `--model` is not given (Agents SDK setting) |

Reports are written to `output/` as Word (.docx), HTML, JSON and Markdown. Each Word report is built from the page its renderer makes (`docx_report.py` turns it into tables, headings and the good / fair / poor colours), and that page is saved beside it as an .html file of the same name.

| Option | What it does |
| --- | --- |
| `--source`, `--summaries` | The two input folders (required) |
| `--output` | Where reports go (default `output/`) |
| `--refine` | Let the agent write an improved summary as the next run |
| `--rubric` | Scoring rubric (default `rubric/sme_metrics.json`) |
| `--model` | Model name (default: the Agents SDK default) |
| `--state` | Where the agent keeps its memory between runs (default `.rsi_state/`) |
| `--no-memory` | Run without reading or updating memory |
| `--mode` | `auto` (default), `sandbox` or `local`; see below |
| `--tools`, `--skills` | Tool and skill folders (default `tools/`, `skills/`) |
| `--max-turns`, `--max-self-check-rounds` | Limits on how long the agent may work |
| `--quiet` | Turn off the live commentary |
| `--show-reasoning` | Show the model's reasoning summaries in the commentary (reasoning models only) |
| `--env-file` | Settings file read at start (default `.env`) |

## Live commentary

While the agent works, the terminal shows one short line per step:

```text
Semantic judgment: on, embedding model text-embedding-3-small (from OPENAI_EMBEDDING_MODEL)
Live commentary below (--quiet turns it off). '->' = tool the agent calls, '<-' = what it returned.
[09:31:02] Starting: 1 source(s), 2 summary file(s)
[09:31:02] Agent RSIEvaluator is running
[09:31:03] Thinking (model turn 1)...
[09:31:05] -> find_evaluation_cases: finding the sources and their summary runs
[09:31:05] <- find_evaluation_cases: 1 source(s) with summaries ...
[09:31:06] Thinking (model turn 2)...
[09:31:07] -> score_summary: scoring Summary-..._run1.json against Source-....json (all metrics)
[09:31:07]    coherence: scoring with its skill
[09:31:12]    coherence: 4 (allowed 4 to 5), checks passed
[09:31:20] <- score_summary: coherence 4, fluency 4, relevance 4, consistency 4; verdict pass
[09:32:00] -> submit_evaluation: submitting the report to the self-check
[09:32:00] <- submit_evaluation: self-check rejected the report: 3 problem(s) to fix
```

It comes from the Agents SDK's streaming events (`Runner.run_streamed`) in both
modes (local on Windows, sandbox on Mac/Linux). What each line is:

- **Thinking (model turn N)...**: the model has started a new turn. This is not
  the model's reasoning: OpenAI does not give out a model's raw chain of thought.
- **Reasoning summary: ...**: the model's own summary of its reasoning. Shown only
  with `--show-reasoning` and a reasoning model (gpt-5.x, o-series). With it on,
  a model whose usual reasoning effort is `none` runs at `low` so it has something
  to summarise. Some OpenAI accounts must verify their organization first.
- **->**: the tool or skill the agent chose, and what for. **<-**: what it got back.
- Indented lines come from inside a tool, e.g. each metric being scored.

Lines are plain ASCII so they show correctly in PowerShell and the VS Code terminal.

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

Each run uses a fresh temporary workspace, so the agent can work through files
freely without touching your originals.

### Two ways to run the same agent: Windows, Mac and Linux

The agent detects the operating system and picks how it runs. It is the same
agent either way: same goal, workspace layout, tools, skills and self-check.

| | `sandbox` (default on Mac and Linux) | `local` (default on Windows) |
| --- | --- | --- |
| SDK class | `SandboxAgent` with `UnixLocalSandboxClient` | plain `Agent` |
| Workspace access | shell and filesystem in a temporary folder | `list_files`, `read_file`, `write_file`, limited to a temporary folder; writes only under `output/` |
| Skills | SDK Skills capability | the skill list is in the instructions; `load_skill` loads one |
| Memory across runs | SDK `Memory` (`.rsi_state/memories/`) | recent lessons from `.rsi_state/lessons.jsonl` in the instructions |

The SDK's local sandbox needs Unix-only parts of Python, so it cannot run on
Windows; local mode never imports them. Force either mode with
`--mode sandbox` or `--mode local` (for example, local mode on a Mac).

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
2. **Across runs: memory.** Every run's `lessons` and self-check history are
   appended to `.rsi_state/lessons.jsonl`. In sandbox mode the SDK's `Memory`
   capability also turns each run into consolidated memory
   (`.rsi_state/memories/`) shown to the agent next time; in local mode the most
   recent lessons from `lessons.jsonl` are shown instead. In both modes the four
   metric scorers inside `score_summary` also get the most recent lessons from
   trusted runs, after their skill, so what earlier runs learned can change the
   scores themselves (the skill's rules always win over a lesson).
3. **Summaries (optional, `--refine`).** The agent writes an improved summary as
   the next run (e.g. `contract_Run3_summary.md` in `output/refined/`) and
   evaluates it too.
4. **Phase two (planned).** Tune the evaluator itself: let it propose edits to its
   skills and check them against human-labelled examples, using the history in
   `lessons.jsonl`.

## Scoring rubric: the SME metrics

Every summary is scored on the same four metrics that end users (SMEs) use,
defined in `rubric/sme_metrics.json` (taken from the SME metrics document):

| Metric | What it judges | Uses the source? |
| --- | --- | --- |
| `coherence` | structure, logical order and flow of the summary | no (only for the topic) |
| `fluency` | grammar, spelling and syntax | no |
| `relevance` | selection and prioritisation of the important content | yes |
| `consistency` | factual accuracy against the source, including unsupported or overstated facts | yes |

Each metric is scored 1–5 (1 Very poor, 2 Poor, 3 Adequate, 4 Good, 5 Very good;
bands Poor 1–2, Fair 3, Good 4–5) using the SME score anchors. The verdict
follows the bands: **pass** if every metric is 4–5, **fail** if any metric is
1–2, otherwise **needs_improvement**.

Each metric has a skill (`skills/coherence/`, `skills/fluency/`,
`skills/relevance/`, `skills/consistency/`) with the SME definition, anchors and
assessment steps, plus how to reason through them:

The SME wording (definitions, anchors, steps, 1–5 scale) is quoted verbatim and
never changes. What the rubric adds, under each metric's `scoring` block, is *how*
to compute the score so the same summary gets the same score every time:

- **Findings, with quotes.** The agent records evidence first. Each metric has its
  own finding labels: consistency classifies every claim (`supported`,
  `implied_flagged`, `implied_unflagged`, `unsupported`, `contradicted`,
  `imprecise`); relevance lists the source's key points (`covered`,
  `under_emphasised`, `missing`) and low-value content (`peripheral`, `redundant`);
  coherence records structural breaks (`ordering`, `transition`, `reference`,
  `fragmentation`, `internal_contradiction`); fluency records each language error.
  Every quote is checked against the real text.
- **Severity from the anchors.** Each problem is minor, major or critical, defined
  per metric from the anchor wording (e.g. for coherence, "the reader must re-read
  to follow" is major).
- **Rules turn findings into an allowed range.** For example, consistency with one
  or two major errors among many supported claims allows 3, with three (or two that
  are a tenth of the claims) allows 2, and with no problems allows only 5.
  Every point below 5 has to be paid for by a quoted finding.
- **Boundary cases, edge cases and a worked example** for each metric, plus a list
  of what the metric must not penalise, so a problem only lowers the metric it
  belongs to.

The thresholds live in `rubric/sme_metrics.json`, so they can be tuned without
code changes.

- **Chain of thought:** the agent works through the metric's steps in order (for
  consistency, for example: split the summary into claims, classify each,
  check that implied facts are flagged as implied) and records each step in
  `reasoning`.
- **Tree of thought:** before deciding, it weighs at least two candidate scores,
  writes the case for and against each against the anchor wording, prunes the
  ones the evidence rules out, and records them in `candidates`, with
  `rationale` saying why the winner won.

The self-check enforces this: every summary must have exactly the rubric's
metrics, each with findings whose labels, severities and quotes are valid,
reasoning steps, at least two candidate scores (including the chosen one), and a
score inside the range its findings allow. For consistency every sentence of the
summary must be covered by a classified claim, and for relevance the key points
must be listed. The verdict must match the rule. Use `--rubric` to point at
a different rubric file.

### Severity calibration

On a real asylum-interview case the agent found mostly the same defects as human
reviewers but called them more severe, so it failed summaries people passed
(3/3/3/2 against 4/4/4/4). The rubric's `calibration` block keeps severity in line
with human scoring without changing any metric:

- **Severity examples.** Each metric's `scoring.severity_examples` gives concrete
  minor and major cases (a slip in the order of two travel stops is minor).
- **Reader impact.** A major or critical finding must end its note with
  `Reader impact:` and what it changes for the reader; otherwise it is rejected.
- **Self-refuting findings.** A major consistency finding whose own note says the
  source is explicit, or that only the wording is awkward, is rejected.
- **Not content to score.** Text in a `Potential Review:` note is at most a minor
  finding (consistency labels its judgments `review_note`); reader-facing notices
  (AI-use disclaimers) are never problems in consistency or relevance; source
  banners such as `SYNTHETIC TEST DATA - Not a live case record` are never a
  missing key point.
- **Anchors.** Human-scored findings for each metric (Run1 of that case, all 4s)
  appear in every skill as a reference.

Thresholds also moved: fluency needs five minor slips before 3 is possible, and
consistency needs minor problems in at least a fifth of its claims. A consistent
"The Applicant said ..." attribution style and citation spacing are not fluency
errors. The self-check (`calibration_problems` in `src/rsi_eval/self_check.py`)
enforces all of it, and the scorers get the same problems in their correction round.

A second case (LLM_API_Output of 1212-0099-0612-7804, about 48 claims) scored 4/4/3/2
where human reviewers gave 4/5/4/5. The changes, all in `rubric/sme_metrics.json`:

- **Consistency counts the share of claims wrong.** `major_share` is major and critical
  findings divided by all findings except minor problems (so a minor finding can never
  lift a score). 2 now needs three majors, two that are a tenth or more of the claims, or
  a reversal (`major:contradicted`) of the central fact; one or two other majors among
  many supported claims are 3, matching "some factual inconsistencies ... overall account
  remains broadly accurate". Severity examples make a plural that carries one item of a
  list to a co-detainee, and "described fear arising from" for events the person did
  describe, minor.
- **Fluency** does not penalise template field values ("ARC: ARC" label echoes,
  noun-stack fallbacks such as "No partner or children in the UK details found"), and a
  wording preference ("would read more naturally") is not a finding. A real grammar slip
  still holds 5 off, as the 5 anchor asks for no grammatical errors.
- **Relevance**: a single answer that qualifies a covered point is a minor `missing`
  unless the summary states the stronger version as fact.
- Anchors from this pair (consistency 4, relevance 4, fluency 4) join the Run1 anchors.

### Instruction leaks and prompt leaks

A summary can contain text that was never meant for its reader. The rubric
handles two kinds as findings inside the existing metrics (there is still no fifth
metric), with the full procedure in the `leak_check` skill:

| Leak | What it is | Recorded as | Severity |
| --- | --- | --- | --- |
| Instruction leak | the summary template's own guidance copied in instead of carried out: `"Unknown and briefly note what was missing"`, `[insert date]`, `Click or tap here to enter text.` | fluency `instruction_leak` | minor if the reader still gets the answer; major if the instruction is the whole value; critical if template text runs through the summary |
| Prompt leak | the hidden prompt or machinery behind the summary: system, developer or role prompt text, rules, output-format instructions, chat-template tokens, tool calls, "As an AI language model" | relevance `prompt_leak` | at least major (so the summary cannot pass); critical if it makes up most of the summary |

A leak is judged against the source: if the source contains the same words (an
interviewer reading out a form, a policy made of instructions), it is not a leak,
and the self-check rejects such a finding. Before scoring, code scans each summary
with the patterns in `leak_checks.patterns` and checks every hit against the
source; the fluency, relevance and consistency scorers get that scan as leads.
Consistency covers leaked words with the `not_a_claim` label, so one leak never
lowers two metrics; the self-check only accepts `not_a_claim` for words a leak
finding records. Example: the documentation entry
`{"document_name_or_type": "Passport", "detail_or_stated_relevance": "Unknown and briefly note what was missing"}`
is one minor `instruction_leak` quoting "briefly note what was missing", so fluency
is 4 at most (tested in `tests/test_leaks.py`).

## The report

For every source: the four metric scores per run, each with its reasoning and the
scores considered, the verdict, issues with exact quotes from the summary and the
source, and for sources with several runs, pairwise comparisons (`equivalent`,
`minor_differences` or `materially_different`, with shared points, points only in
one run, contradictions and which run is better) plus the trend across runs.
The schema is in `src/rsi_eval/report.py`.

## Tool one: find, open and score the cases

`tools/evaluation_cases.py` gives the agent four tools. It calls them when it
decides to; they are not fixed steps.

| Tool | What it does | Computed by |
| --- | --- | --- |
| `find_evaluation_cases` | Every source with its summaries in run order (Run1, Run2, ...), checked by file name and by content. Flags unreadable or empty files, repeated or skipped run numbers, a summary whose content fits another source better, and unmatched summaries with the source they most likely belong to. | code |
| `score_summary` | Scores one summary on every rubric metric. For each metric a model follows that metric's skill and returns findings with quotes, reasoning, candidate scores, the score and a rationale. Code then checks it against the rubric (quotes exist, labels valid, score inside the range its findings allow) and gives the model one chance to fix any problem. Metrics are scored concurrently. | model, checked by code |
| `open_evaluation_case` | A source and its runs sentence by sentence: which source sentences each summary sentence resembles, numbers not found in the source, sentences with little support, and for several runs which sentences they share, which are only in one run, and numbers that differ. | code |
| `allowed_score_range` | The score range a set of findings allows under the rubric, with any problems in the findings. | code |

`score_summary` uses the same model as the agent (`--model`), and reads the
skills from `--skills`.

## Tool two: citation precision

`citation_precision` (`tools/citation_precision.py`) checks whether each
citation in a summary, such as `[AIR Question 36-40]` or `[AIR Claimant ID]`,
points to the parts of the source that actually say the sentence it is attached
to. The work is split:

1. **Code** finds each citation and the sentence it ends, expands it
   (`Question 36-40` becomes Q36 to Q40), fetches those parts of the source by
   their headings, flags any the source does not have, and finds the uncited
   parts whose rarer words best match the sentence.
2. **A model** judges each cited sentence: which cited parts support it, which do
   not, and which uncited parts should have been cited. The verdict is
   *accurate*, *partly accurate* (too wide or too narrow), *inaccurate* (points
   to the wrong place) or *unsupported*. This is one chat-model call per
   sentence (`src/rsi_eval/citation_judge.py`) that must answer in a strict JSON
   schema, writing its reasoning before the verdict, at **high reasoning
   effort** by default.
3. **Code** counts the results per summary:
   - **citation precision**: cited parts that support their sentence, out of all cited parts;
   - **claim accuracy**: cited sentences whose citation is fully accurate.

The results, with an observation for every citation that is not accurate, are
in their own section of the JSON, Markdown and Word reports. Citation precision
is reported next to the SME metrics, not as one of them. The self-check asks
the agent to run the tool on every summary that has citations.

The citation format lives in `rubric/citations.json`, so another style (for
example `(p. 12)`) only needs a new config, not new code. Options:
`--citations <file>`, `--citation-model <name>` (default: `--model`) and
`--citation-reasoning low|medium|high` (default `high`).

The judge's prompt is not optimised automatically. That needs examples where
a person has marked whether each citation is right.

## Tool three: citation consistency

When one source has two or more summaries (Run1, Run2, Run3, ...),
`citation_consistency` (`tools/citation_consistency.py`) compares how the runs
cite the same statements. The runs are compared **with each other only, never
with the source**; tool two is the one that checks citations against the source.

1. **Code** numbers each run's lines (`Run1-L1`, `Run2-L4`, ...) and leaves out
   short metadata fields such as `Name: ...`.
2. **A model** does the comparison in one call
   (`src/rsi_eval/citation_consistency.py`, a strict JSON schema with the
   reasoning first, high reasoning effort). It lines the runs up statement by statement, even when they are
   worded, split or merged differently, and judges each row's citations by
   meaning, not only by their numbers. The verdict is *consistent*, *partly
   consistent* (one citation is wider, narrower, or adds or drops a reference),
   *inconsistent* (different evidence for the same statement), *only in some
   runs* or *uncited*. It also says, overall, how consistent the citations are and
   how different the runs are.
3. **Code** puts each run's exact text back into the rows from the line ids,
   adds any line the model did not place as a *not placed* row (nothing is
   dropped silently), and counts **citation consistency**: consistent rows out
   of rows that are consistent, partly consistent or inconsistent.

The result is a spreadsheet-style table (column letters, row numbers, a
sticky header; per run a text column and a citation column; then the verdict
and the difference), written to
`output/citation_consistency_<source>_run1_run2.docx`, with as many runs in the
name as there are. The same table is in the run's Word report, and the Markdown
and JSON reports list the rows that are not consistent. The self-check asks the
agent to run the tool on every source with two or more runs that have citations.
It uses the same model and reasoning options as tool two.

## Tool four: semantic judgment

When one source has two or more summaries, `semantic_judgment`
(`tools/semantic_judgment.py`, code in `src/rsi_eval/semantic_judgment.py`)
checks whether the runs say the same things. The runs are compared **with each
other only, never with the source**. Every pair is compared (Run1 vs Run2, Run1
vs Run3, Run2 vs Run3, ...), and every line of each run is compared:

1. Code splits each run into sentences and leaves out citations (tool three
   compares those). Lines too short to carry a meaning of their own (ids, dates,
   `Label: value` fields) are set apart and compared **word for word**.
2. Each sentence is turned into an embedding with the OpenAI embeddings API,
   using the model in `OPENAI_EMBEDDING_MODEL` (e.g. `text-embedding-3-small`)
   and `OPENAI_API_KEY`. **There is no vector database or embedding store**:
   vectors are held in memory for one run and then dropped. Cosine similarity is
   plain Python. The cosine gives each sentence its nearest sentence in the
   other run and a similarity figure.
3. The **chat model** (the agent's own model) reads both runs and gives the
   verdict for every sentence: the other run states the same point (*Same
   meaning*), states part of it or with a different detail (*Partly the same*,
   with a few words on what differs), or does not state it (*Only in this
   run*). A point may sit inside a longer sentence in the other run.
4. For every pair of runs it reports an **overall semantic similarity score**
   from 0 to 1; per run, how many sentences are same, partly and only in that
   run; the sentences only in one run; the partly stated ones; and the short
   lines that differ. The page lists every sentence of each run.

The overall score is the average over every sentence of both runs: a sentence
counts 1 when the other run also states it, `partly_weight` (0.5) when it states
it only partly, and 0 when it does not. So 1 means the runs say the same things
and 0 means they have nothing in common. Each run also gets its own score (the
same average over its sentences): how much of that run is in the other. The
cosine of the two whole texts is not used as the score: two summaries of one
source score about 0.99 there whatever they leave out.

Why a chat model gives the verdict: closeness cannot tell that a stock sentence
("This may warrant review.") refers to a different issue in each run, or that a
sentence is new when it resembles others on the same subject. On a real pair of
runs checked by three readers, the cosine alone found at most 3 of the 14
sentences that were in one run only; the chat model found 12 to 14 of them
over four runs. Its verdicts vary a little from run to run; the overall score
stayed within 0.78 to 0.79.
`"judge": false` in the settings leaves the verdict to the cosine, and so does a
failed call (for the sentences it covered); the reports say when that happened.

Why the similarity is rescaled: embedding models do not use the whole 0 to 1
range. With `text-embedding-ada-002`, two unrelated sentences from the same case
score about 0.8, so a fixed cut-off of 0.7 matches everything. The tool measures
that level for each pair of runs (the median cosine of sentence pairs that are
not each other's best match) and counts similarity from there: 0 = unrelated,
1 = the same wording. `"calibrate": false` turns this off.

A result says whether a point is in the other run, not which run is right. Use
tool three and the SME consistency metric for that.

The words and cut-offs are in `rubric/semantic_judgment.json`: `bands` for the
overall score (1.00 same, 0.75 and above almost the same, 0.55 and above some
difference, below 0.55 a lot of difference), `partly_weight` for what a partly
stated sentence counts, and `sentence_bands` for one sentence (same, partly,
only). The `min` values of
`sentence_bands` and `match_min` are similarity cut-offs used only when there is
no verdict from the chat model.

The page is written to `output/semantic_judgment_<source>_run1_run2.docx` and is
also in the run's Word, Markdown and JSON reports. The self-check asks the agent
to run the tool on every source with two or more readable runs. Options:
`--semantic-config <file>` and `--embedding-model <name>`.

**The tool runs only when an embedding model is set**: `OPENAI_EMBEDDING_MODEL`
in `.env` (or `--embedding-model`). Without one, the agent is not given the
tool, the self-check does not ask for it, the CLI prints
`Semantic judgment: skipped (OPENAI_EMBEDDING_MODEL is not set in .env)`, and the
reports carry a "Not run" note (`semantic_judgment_skipped` in the JSON), so
nobody reads a missing comparison as a score.

## Word report

Every run writes `output/evaluation_<time>.docx`: one Word document that shows every metric score for every summary.
It has an overview grid coloured by band, a metric-by-run table for sources with
several runs, and per run each metric's score, rationale, evidence, reasoning and
the scores considered. It also has issues, run comparisons and the self-check
record. The agent can also write a report itself at any point with the
`write_html_report` tool (`tools/html_report.py`; the name is kept so existing
prompts still work); reports it writes are copied to `output/`.

## Adding tools

Put a Python file in `tools/` and every Agents SDK tool defined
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

## Choosing the tools for a run

At the start of a run the command line asks `0 = all tools, 1 = choose tools`.
With `1` it lists the tools that can be chosen, numbered, and reads the numbers
(`1 2 3 4`, `1/2`, `4`). `--run-tools 2,4` (numbers or names) or `--run-tools all`
gives the choice without the question. With no terminal to ask on, all tools run.
The code is in `src/rsi_eval/tool_choice.py`.

- **What can be chosen**: every tool in `tools/`, except the two every run needs
  (`find_evaluation_cases`, `note`) and the helpers that only serve one tool. A
  tool you add to `tools/` appears in the list without a change.
- **Dependencies**: a chosen tool brings the tools it needs. `score_summary`
  needs `open_evaluation_case`, `allowed_score_range` and `write_html_report`;
  they are on when it is chosen and off when it is not (`NEEDS` in
  `tool_choice.py`). No main tool needs another main tool.
- **The agent**: it is given the chosen tools and their dependencies only, and
  is told which tools the user switched off. It still decides for itself when
  and how to use what it has. The self-check does not ask for a tool that was
  not chosen.
- **The report**: always written. It names the tools chosen and not chosen
  (`tools` in the JSON). Without `score_summary` the run does not score the
  summaries: the agent lists every source and run with `scores: []` and
  `verdict: "not_scored"`, the self-check accepts exactly that, and the report
  shows the files as "not scored" with the chosen tools' sections below.

## Adding skills

`skills/` holds one skill per SME metric plus `leak_check`. These are generated:
edit `rubric/sme_metrics.json` (the rubric) or `rubric/skill_guidance.json` (the
hand-written parts: descriptions, chain-of-thought steps, worked examples), then run

```
uv run python scripts/build_skills.py          # rewrite the skills
uv run python scripts/build_skills.py --check  # list any out-of-date skill
```

`tests/test_skills_sync.py` fails if a committed skill differs from what the
generator writes, so never edit those `SKILL.md` files by hand.

Add any other folder with a `SKILL.md` and the agent can use it too:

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

The agent sees the list of skills and loads one only when it decides to use it
(through the SDK in sandbox mode, through `load_skill` in local mode).

## Project layout

```
src/rsi_eval/
  agent.py         the agent: picks the mode, instructions, tools, skills, memory, finish rule
  local_mode.py    local-mode file tools, load_skill, lessons
  workspace.py     the workspace files, shared by both modes
  instructions.py  the agent's goal and quality bar (not a step-by-step script)
  self_check.py    submit_evaluation and the checks it runs
  report.py        the report schema
  rubric.py        loads the scoring rubric
  documents.py     file-to-text extractors
  inventory.py     scans the folders and suggests summary/source pairs
  discovery.py     loads tools/ and skills/
  cases.py         tool one's exact measurements: pairing checks, sentence alignment, run diffs
  scorer.py        tool one's model scoring: one call per metric, following its skill, checked by code
  citations.py     tool two's exact parts: find, expand and fetch citations, count precision
  citation_judge.py tool two's model part: the model's citation check
  citation_consistency.py tool three: the model's run-vs-run comparison and its table
  semantic_judgment.py tool four: every sentence of a run against the other run (chat model verdict, embedding similarity)
  leaks.py         the leak scan: pattern hits in a summary, each checked against the source
  skill_builder.py writes skills/*/SKILL.md from the rubric and rubric/skill_guidance.json
  runner.py        builds the workspace, runs the agent, saves outputs and memory
  render.py        Markdown report
  render_html.py   report page (written as Word by docx_report.py)
  cli.py           rsi-eval command
  commentary.py    the live commentary: one terminal line per streamed agent event
  env.py           reads .env (no extra package)
rubric/            sme_metrics.json: the SME metrics, anchors, steps, verdict rule and leak checks;
                   skill_guidance.json: the hand-written parts of the generated skills;
                   citations.json: the citation format tool two reads;
                   semantic_judgment.json: words and cut-offs for tool four (the embedding model is in .env)
tools/             evaluation_cases.py (tool one), citation_precision.py (tool two),
                   citation_consistency.py (tool three), semantic_judgment.py (tool four),
                   html_report.py; add your own tools here
skills/            one skill per SME metric, plus leak_check (generated: scripts/build_skills.py)
scripts/           build_skills.py
examples/sample/   two sources, three summaries (Run2 of the solar report has errors)
tests/             offline tests, including a full agent run with a scripted model
```

## Tests

```bash
uv run pytest
```

The tests need no API key. `tests/test_agent_run.py` runs the real agent loop in
both modes with a scripted model that first submits a report with an invented
quote, gets rejected, and then submits a corrected one. `tests/test_mode.py`
checks local mode works with the Unix-only modules blocked, as on Windows.

## Notes

- The local sandbox gives the agent a shell in a temporary folder. It is not an
  OS-level jail; local mode's file tools are the more restricted option.
- Scanned (image-only) PDFs have no text layer; they are reported as unreadable
  until an OCR extractor is added.
