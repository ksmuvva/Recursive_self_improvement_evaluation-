# RSIEvaluator

One agent (OpenAI Agents SDK) that scores summaries against their source documents
and compares summary runs (`Run1_summary`, `Run2_summary`, ...) with each other.

## Install

Windows PowerShell, from the repo folder (needs [uv](https://docs.astral.sh/uv/)):

```powershell
uv sync
Copy-Item .env.example .env
```

Mac/Linux: `uv sync` then `cp .env.example .env`.

Then edit `.env`:

```
OPENAI_API_KEY=sk-...                          # required
OPENAI_DEFAULT_MODEL=gpt-6-astra               # optional; the model the agent uses
OPENAI_REASONING_EFFORT=low                    # optional; none, minimal, low, medium or high
OPENAI_EMBEDDING_MODEL=text-embedding-3-small  # optional; leave it out and semantic judgment is skipped
```

The agent reads `.env` when it starts. A variable already set in your shell wins.

## Where to put your files

Put the documents to evaluate in the `User_input` folder that comes with the repo:

```
User_input/
  Source/      the source documents
  summaries/   the summaries of those sources
```

- Files can be PDF, DOCX, JSON, TXT, Markdown or HTML.
- Name each summary after its source, with a run number: `contract.pdf` is matched by
  `contract_Run1_summary.docx`, `contract_Run2_summary.txt`, and so on. If there is only
  one source, every summary is matched to it.
- Put two or more runs of a source in `summaries/` to get run comparisons, citation
  consistency and semantic judgment. With one run these are skipped.
- Files you put in `User_input/` are ignored by git, so your documents are never committed.

## Run

```powershell
uv run process_summary
```

This evaluates everything in `User_input` and writes the reports (Word, JSON, Markdown)
to `output/`. With the virtual environment active (`.\.venv\Scripts\Activate.ps1`),
`process_summary` on its own works from any folder.

### Choosing the tools for a run

At the start you are asked which tools to run:

```
Which tools do you want to run? 0 = all tools, 1 = choose tools: 1
Tools you can choose:
  1. score_summary: Score one summary against its source on the rubric metrics, ...
  2. citation_precision: Check every citation in one summary against the cited parts of its source.
  3. citation_consistency: Compare the citations of every summary run of one source with each other ...
  4. semantic_judgment: Compare every summary run of one source with each other ...
Numbers of the tools to run (for example 1 2 3 4, or 1/2, or 4): 2 4
```

- `0` runs everything. `1` shows the list; type the numbers of the tools you want, separated
  by spaces, commas or slashes.
- The agent gets the chosen tools and the tools they need. It still decides for itself when
  and how to use them.
- A report is always written. It says which tools were chosen and which were not. Without
  `score_summary` the summaries are listed but not scored.
- To choose without being asked: `uv run process_summary --run-tools 2,4` (numbers or names),
  or `--run-tools all`. With no terminal to ask on (a script, a scheduled run), all tools run.

### PDFs

PDFs are converted to JSON first, into `User_input/json/`, and the evaluation runs on
that copy. A PDF breaks sentences at page ends and repeats headers and footers; the
JSON has them joined up. An interview transcript PDF (`QUESTION n` / `ANSWER` blocks)
becomes numbered questions and answers, so citations such as `[AIR Question 53]` find
their answer. To convert without evaluating:

```powershell
uv run pdf_to_json User_input/summaries --out converted
```

Options pass through, for example `uv run process_summary --quiet` (hide the live
commentary) or `--refine` (also write an improved summary). `uv run rsi-eval --help`
lists every option.

To use other folders, call `rsi-eval` directly, for example on the bundled sample:

```powershell
uv run rsi-eval --source examples/sample/sources --summaries examples/sample/summaries
```

## Tools the agent can call

| Tool | What it does |
| --- | --- |
| `find_evaluation_cases` | Lists every source with its summaries in run order. The agent calls it first to plan its work. |
| `open_evaluation_case` | Opens one source and its summaries sentence by sentence, with which source sentences each summary sentence matches. For two or more runs it also shows what the runs share and where they differ. |
| `score_summary` | Scores one summary on coherence, fluency, relevance and consistency (1 to 5) using the metric skills. Code checks every score against the rubric and the quoted evidence. |
| `allowed_score_range` | Checks one metric's findings (quotes, labels, severities) against the rubric. It returns the score range those findings allow. |
| `citation_precision` | Checks every citation in a summary against the parts of the source it cites. It reports precision, claim accuracy and each citation that is wrong, too wide or too narrow. |
| `citation_consistency` | Compares the citations of all runs of one source with each other. It reports how often the runs cite the same evidence and writes the table as a Word document. |
| `semantic_judgment` | Compares all runs of one source with each other, sentence by sentence: is each sentence also in the other run, partly, or only in this one? The chat model gives the verdict and the embedding model gives the similarity. Ids and dates are compared word for word. Runs only when `OPENAI_EMBEDDING_MODEL` is set. |
| `source_faithfulness` | Checks every summary sentence against the source itself: supported, partly supported, contradicted, or not in the source. The embedding model finds the 20 closest source sentences, the chat model reranks them to 5 and gives the verdict. Record-keeping lines in the source and template lines in the summary are left out; cosine is shown with a match strength and does not count towards the score. Runs only when `OPENAI_EMBEDDING_MODEL` is set. |
| `write_html_report` | Writes a report as a Word document with all the metric scores. Useful for a draft; it does not submit anything. |
| `note` | Lets the agent write down a plan or a critique of its draft. Nothing is saved. |
| `submit_evaluation` | Submits the finished report, which is checked against the real files. Any problems come back for the agent to fix and resubmit. |
| `list_files`, `read_file`, `write_file`, `load_skill` | File access and skill loading on Windows (local mode). On Mac/Linux the agent gets a sandbox shell instead. |

## Reading the scores: semantic judgment and source faithfulness

Both tools give a score from **0 to 1**. Both work sentence by sentence, and the score is the average over the sentences:

| Each sentence counts | Semantic judgment (run vs run) | Source faithfulness (summary vs source) |
| --- | --- | --- |
| **1** | the other run states the same point | the source supports it |
| **0.5** | the other run states it only partly | the source supports it only partly |
| **0** | only in this run | contradicted by the source, or not in the source |

So a score of **0.80** means about 80% of the content holds up. For example, 8 of 10 sentences count 1 and 2 count 0, or 6 count 1 and 4 count 0.5. A sentence the chat model could not judge is left out of the faithfulness score and reported as an error.

**The two tools answer different questions:**

- **Semantic judgment = consistency.** Do two runs of the summariser, made from the same source, say the same things? It does not look at the source, so two runs that make the same mistake still score high.
- **Source faithfulness = accuracy.** Is everything the summary says backed by the source? This is the check for invented or wrong content.

**How to read a score:**

| Score | Semantic judgment | Source faithfulness |
| --- | --- | --- |
| 0.995 to 1 | **Same:** the runs say the same things | **Good** (0.90 and above): almost every sentence is supported |
| 0.75 to 0.99 | **Almost the same:** a few points differ | **Fair** (0.70 to 0.89): some sentences need checking |
| 0.55 to 0.74 | **Some difference:** worth a look | **Poor** (below 0.70): many sentences are unsupported |
| below 0.55 | **A lot of difference** | |

The semantic judgment bands are set in `rubric/semantic_judgment.json`. The faithfulness colours are fixed in the code. The 0.5 for "partly" is a starting value; neither the weights nor the bands have been calibrated against human scores yet. Each report lists the sentences behind the score: for faithfulness, every unsupported sentence with the source evidence and what is wrong.

**Source faithfulness: what counts and what does not.**

- **The score comes only from the verdicts** above. Cosine similarity only finds candidate source sentences for the judge; it never counts towards the score.
- **Cosine is shown with a match strength**, for example **0.84 (0.36)**. Raw cosine from the embedding model sits in a narrow high band, so even an invented sentence about the same applicant can score 0.84. Match strength rescales it against the source's own baseline (the median cosine of every summary sentence against every source sentence, leaving out each sentence's best match, the same measure semantic judgment uses; saved as `cosine_baseline`): **0** means no closer than an unrelated sentence, **1** means identical.
- **Every verdict has a reason**, including supported ones, and each source passage shown as evidence carries its interview question number, for example **P105 (Q36)**. Semantic judgment also gives a reason for every verdict; it never uses the source, so it shows the matching sentence in the other run instead.
- **Summary template lines are not checked**, because there is nothing in them to find in the source: headings such as "Basis of claim" or "List of documentation 2", banners, and the fixed note "This may warrant review." They are listed in the report under "Template lines not checked" (`SUMMARY_SKIP` in `faithfulness.py`). Every other line is checked, including Potential Review sentences and short table rows such as "Claimed age 25".

**Experimental: ontology check.** `experimental/ontology_source_vs_summary.py` is separate from the agent and changes no score above. It files the facts of the source and the summary under the summary's own sections, then reports faithfulness, coverage of key source facts and contradictions in its own report (`output/experimental_ontology_*.docx`). Run it with no arguments, `python experimental/ontology_source_vs_summary.py`, to check every summary in `User_input` against its source (PDFs are converted and paired as `process_summary` does, and settings come from `.env`), or give one pair: `python experimental/ontology_source_vs_summary.py SOURCE.json SUMMARY.json`. Its tests: `python -m pytest experimental`.

Design notes, the rubric and how to add tools or skills: [docs/details.md](docs/details.md).
