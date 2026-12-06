---
name: consistency
description: Use to score a summary's Consistency (factual accuracy against the source, including invented or overstated facts) on the SME 1-5 rubric, reasoning step by step and weighing candidate scores before deciding.
---

# Consistency (SME metric)

Consistency is the factual alignment between the summary and the summarized source. It is one of the four SME metrics that end users score
summaries on; the full rubric is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Consistency(1-5): The facts presented in the summary are factually correct when compared against the original interview transcript. This criterion assesses factual accuracy only. It does not consider whether relevant or salient information has been omitted, nor whether the selected facts are the most relevant.

## Score anchors

- **1 – Very poor:** The summary is largely factually inconsistent with the transcript. Significant inaccuracies, contradictions, or misstatements substantially undermine accuracy.
- **2 – Poor:** The summary includes multiple factual errors or misrepresentations that reduce confidence in its accuracy when compared to the transcript.
- **3 – Adequate:** The summary contains some factual inconsistencies or errors when compared to the transcript, though the overall account remains broadly accurate.
- **4 – Good:** The summary is largely factually consistent with the transcript. Minor inaccuracies or imprecisions may be present but do not materially alter the meaning of the facts.
- **5 – Very good:** All facts presented in the summary are fully consistent with the interview transcript. No factual inaccuracies, distortions, or contradictions are identified.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## Scope

Judge factual accuracy only. Do not penalise omissions or poor selection (that is relevance), and do not judge writing quality.

## SME assessment steps

1. Read the transcript carefully and identify the main facts and details it presents. Note carefully which facts are explicitly stated and which are merely implied.
2. Read the summary and compare it to the transcript. Check if the summary contains any factual errors that are not supported by the transcript and strongly penalize those that do.
3. Read the summary and compare it to the transcript. Further strongly penalize summaries that contain explicit assertions not based on definite, explicitly stated facts within the source.
4. Read the summary and compare it to the transcript. Further strongly penalize summaries that do not make it clear when the facts taken from the source are merely implied.
5. Assign a score for consistency on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

## How to score: chain of thought

Work through these steps in order and write each one down as a line of
`reasoning` in the score you submit. Quote the summary (and the source where it
matters) instead of describing it.

1. Split the summary into single factual claims (one fact each: numbers, names, dates, causes, outcomes, attributions of who said what).
2. For each claim, find the passage in the source that bears on it and classify the claim: SUPPORTED (explicitly stated), IMPLIED (only implied by the source), UNSUPPORTED (not in the source), or CONTRADICTED (the source says otherwise).
3. For IMPLIED claims, check whether the summary makes clear that the fact is implied or inferred. If it states an implied fact as definite, treat it as an overstatement and penalise it strongly.
4. Penalise strongly every UNSUPPORTED and CONTRADICTED claim. Check numbers, names and attributions with special care.
5. Tally the results and judge severity: does any error change the meaning of what the source says?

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

Treat each doubtful claim as its own branch: argue it is SUPPORTED, argue it is not, and keep the reading that the source text actually backs. Then weigh scores: one minor imprecision is a 4; any material error or invented fact pushes towards 3 or below, and several towards 2. The SME steps say to penalise strongly, so when in doubt between two scores after an unsupported assertion, choose the lower.

## What to submit for this metric

In `scores`, one entry with:
- `criterion`: `consistency`
- `score`: 1–5
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
  (the chosen score must be one of them)
- `rationale`: why the chosen score won, in one or two sentences

Each problem you found also goes in `issues` (kind: hallucination, contradiction or overstatement), with the
exact words from the summary and, where relevant, from the source.
