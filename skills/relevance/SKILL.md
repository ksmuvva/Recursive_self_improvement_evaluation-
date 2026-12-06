---
name: relevance
description: Use to score a summary's Relevance (whether it selects and prioritises the most important content of the source) on the SME 1-5 rubric, reasoning step by step and weighing candidate scores before deciding.
---

# Relevance (SME metric)

Relevance is selection of important content from the source. It is one of the four SME metrics that end users score
summaries on; the full rubric is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Relevance(1-5): The facts included in the summary are the most relevant when judged against the original interview transcript. The summary prioritises key information and omits peripheral or low-value detail. This criterion assesses the selection and prioritisation of content, not whether the facts presented are correct.

## Score anchors

- **1 – Very poor:** The summary fails to capture the most relevant facts from the interview. Content selection is largely inappropriate or unfocused.
- **2 – Poor:** The summary gives limited priority to the most relevant facts. Important points are missing, obscured, or outweighed by peripheral information.
- **3 – Adequate:** The summary includes a mix of relevant and less relevant facts. Some key information may be under-emphasised, or some lower-value detail included.
- **4 – Good:** The summary focuses on the main relevant facts, with minor inclusion of less important detail.
- **5 – Very good:** The summary includes only the most relevant facts from the interview. Key points are clearly prioritised, with no unnecessary or peripheral information.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## Scope

Judge which content was selected and how it is prioritised. Do not penalise factual errors here (that is consistency), and do not judge writing quality.

## SME assessment steps

1. Read the transcript document carefully and identify the main points it contains.
2. Assess how well the summary covers the main points of the transcript, and how much irrelevant or redundant information it contains.
3. Assign a score for relevance on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

## How to score: chain of thought

Work through these steps in order and write each one down as a line of
`reasoning` in the score you submit. Quote the summary (and the source where it
matters) instead of describing it.

1. Read the source and list its main points, ranked by importance (what someone who did not read the source most needs to know). Keep the list short: usually 3 to 8 points.
2. For each main point, mark it as covered, partly covered or missing in the summary, with the summary's words where covered.
3. List everything in the summary that is peripheral, low-value or redundant, with the exact words.
4. Check prioritisation: are the most important points given prominence (early, with enough space), or buried behind minor detail?
5. Weigh the omissions against the peripheral content: which important points are missing, and how much space is spent on things that do not matter?

## Before deciding: tree of thought

Do not commit to the first score that comes to mind.

1. **Branch.** Name at least two candidate scores that the evidence could
   support, usually the two adjacent anchors your findings sit between.
2. **Argue each branch.** For each candidate, write the case for it and the case
   against it, using the evidence from your reasoning and the exact anchor
   wording above.
3. **Prune.** Drop any candidate whose anchor description contradicts something
   you found. If a finding is doubtful, go back to the text and settle it
   before choosing.
4. **Decide.** Choose the candidate that best matches the anchor wording, and
   state in one or two sentences why it beat the others.

Typical branches: all key points present but with some filler, 4 or 3? One key point missing, 3 or 2? Test each branch against the anchor: "important points are missing ... or outweighed" (2) versus "some key information may be under-emphasised" (3).

## What to submit for this metric

In `scores`, one entry with:
- `criterion`: `relevance`
- `score`: 1–5
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
  (the chosen score must be one of them)
- `rationale`: why the chosen score won, in one or two sentences

Each problem you found also goes in `issues` (kind: omission (or redundancy for peripheral content)), with the
exact words from the summary and, where relevant, from the source.
