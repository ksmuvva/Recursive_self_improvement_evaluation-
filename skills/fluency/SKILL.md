---
name: fluency
description: Use to score a summary's Fluency (grammar, spelling, syntax and readability of the summary) on the SME 1-5 rubric, reasoning step by step and weighing candidate scores before deciding.
---

# Fluency (SME metric)

Fluency is the quality of the summary in terms of grammar, spelling and syntax. It is one of the four SME metrics that end users score
summaries on; the full rubric is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Fluency(1-5): The language used in the summary is fluent, grammatically well-structured, and free from spelling errors. You do not need to refer to the interview transcript, just judge the summary.

## Score anchors

- **1 – Very poor:** The summary lacks fluency. Pervasive language errors and poor structure significantly impede understanding and readability.
- **2 – Poor:** The summary has frequent grammatical, spelling, or structural issues. Sentence construction is often unclear, making the text difficult to read in places.
- **3 – Adequate:** The summary is understandable, but the language is occasionally awkward or repetitive. Some grammatical or spelling errors are present and may slightly affect readability.
- **4 – Good:** The summary is generally fluent and well written. Minor issues with wording, flow, or grammar may be present but do not impede understanding.
- **5 – Very good:** The summary is exceptionally fluent. Language is clear, concise and well-structured throughout, with no spelling or grammatical errors. It reads smoothly and is immediately easy to understand.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## Scope

Judge only the language of the summary. Do not use the source. Structure across sentences is coherence; content choices are relevance; facts are consistency.

## SME assessment steps

1. Read the summary and evaluate its fluency based on the given criteria.
2. Assign a score for fluency on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

## How to score: chain of thought

Work through these steps in order and write each one down as a line of
`reasoning` in the score you submit. Quote the summary (and the source where it
matters) instead of describing it.

1. Read the summary once for readability: note any sentence you had to read twice.
2. Go sentence by sentence and list every grammatical error, spelling mistake, punctuation problem and malformed sentence, with the exact words.
3. List awkward, wordy or repetitive phrasing, with the exact words.
4. Count the errors and judge their effect: do they impede understanding, slightly affect readability, or not matter?
5. Separate genuine errors from acceptable style choices (bullet points, abbreviations, house style) so you do not penalise them.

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

Typical branches: no errors at all but a little wordy, 4 or 5? A few spelling slips, 3 or 4? The deciding question is the anchor wording: "do not impede understanding" (4) versus "may slightly affect readability" (3).

## What to submit for this metric

In `scores`, one entry with:
- `criterion`: `fluency`
- `score`: 1–5
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
  (the chosen score must be one of them)
- `rationale`: why the chosen score won, in one or two sentences

Each problem you found also goes in `issues` (kind: fluency), with the
exact words from the summary and, where relevant, from the source.
