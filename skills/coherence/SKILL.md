---
name: coherence
description: Use to score a summary's Coherence (structure, logical order and flow of the summary itself) on the SME 1-5 rubric, reasoning step by step and weighing candidate scores before deciding.
---

# Coherence (SME metric)

Coherence is the collective quality of all sentences. It is one of the four SME metrics that end users score
summaries on; the full rubric is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Coherence(1-5): The summary has a clear and logical structure, with ideas presented in a well-organised and easy-to-follow manner. Sentences and paragraphs flow logically, and the document reads as a coherent whole. This assessment is based solely on the structure and internal organisation of the summary itself and does not require reference to the interview transcript.

## Score anchors

- **1 – Very poor:** The summary has little or no coherent structure. Ideas are disjointed or fragmented, significantly impairing readability.
- **2 – Poor:** The summary lacks a clear logical structure. Ideas are poorly ordered or weakly connected, making the document difficult to follow in places.
- **3 – Adequate:** The summary has a basic structure, but transitions between ideas may be unclear or uneven. Some reordering or tightening would improve coherence.
- **4 – Good:** The summary is generally well structured and easy to follow. Minor issues with flow or organisation may be present but do not disrupt overall coherence.
- **5 – Very good:** The summary has a clear, logical, and well-organised structure throughout. Ideas flow naturally, with effective sequencing of sentences and paragraphs, and the document reads as a coherent whole.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## Scope

Judge only the structure and internal organisation of the summary. Use the source only to know what the topic is. Missing or unimportant content is relevance; wrong facts are consistency; grammar and spelling are fluency.

**Note:** The SME criteria say coherence is judged on the summary alone, while the SME steps mention the transcript. The transcript is used only to know the topic; the score reflects structure and flow, not coverage (that is relevance).

## SME assessment steps

1. Read the transcript carefully and identify the main topic and key points.
2. Read the summary and compare it to the transcript. Check if the summary covers the main topic and key points of the transcript, and if it presents them in a clear and logical order.
3. Assign a score for coherence on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

## How to score: chain of thought

Work through these steps in order and write each one down as a line of
`reasoning` in the score you submit. Quote the summary (and the source where it
matters) instead of describing it.

1. Skim the source just enough to name its main topic in one sentence.
2. Outline the summary: list its ideas in the order they appear, one line each.
3. Check the order: is there an evident organising principle (chronological, by theme, problem then outcome)? Note any idea that appears out of place.
4. Check the links: for each move from one idea to the next, is the connection clear? Note abrupt jumps, dangling references ("this", "they" with no clear referent) and ideas that contradict each other within the summary.
5. Check the whole: does it read as one piece with a beginning and an end, or as a list of fragments?
6. List the problems you found, each with the exact words from the summary, and say how much each one disrupts reading.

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

Typical branches: is a choppy but complete summary a 3 (transitions unclear) or a 4 (minor issues that do not disrupt)? Ask whether a reader would have to re-read to follow it: if yes, the 4 branch fails.

## What to submit for this metric

In `scores`, one entry with:
- `criterion`: `coherence`
- `score`: 1–5
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
  (the chosen score must be one of them)
- `rationale`: why the chosen score won, in one or two sentences

Each problem you found also goes in `issues` (kind: incoherence), with the
exact words from the summary and, where relevant, from the source.
