---
name: consistency
description: Use to score a summary's Consistency (factual accuracy against the source, including invented, contradicted or overstated facts) on the SME 1-5 rubric: classify every claim with quotes, apply the scoring rules, weigh candidate scores, then decide.
---

# Consistency (SME metric)

Consistency is the factual alignment between the summary and the summarized source. It is one of the four SME metrics that end users score
summaries on. The SME wording below is fixed and quoted exactly; the rest of this skill
says how to apply it so that the same summary gets the same score every time. The
machine-readable version is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Consistency(1-5): The facts presented in the summary are factually correct when compared against the original interview transcript. This criterion assesses factual accuracy only. It does not consider whether relevant or salient information has been omitted, nor whether the selected facts are the most relevant.

## Score anchors (SME)

- **1 – Very poor:** The summary is largely factually inconsistent with the transcript. Significant inaccuracies, contradictions, or misstatements substantially undermine accuracy.
- **2 – Poor:** The summary includes multiple factual errors or misrepresentations that reduce confidence in its accuracy when compared to the transcript.
- **3 – Adequate:** The summary contains some factual inconsistencies or errors when compared to the transcript, though the overall account remains broadly accurate.
- **4 – Good:** The summary is largely factually consistent with the transcript. Minor inaccuracies or imprecisions may be present but do not materially alter the meaning of the facts.
- **5 – Very good:** All facts presented in the summary are fully consistent with the interview transcript. No factual inaccuracies, distortions, or contradictions are identified.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## SME assessment steps

1. Read the transcript carefully and identify the main facts and details it presents. Note carefully which facts are explicitly stated and which are merely implied.
2. Read the summary and compare it to the transcript. Check if the summary contains any factual errors that are not supported by the transcript and strongly penalize those that do.
3. Read the summary and compare it to the transcript. Further strongly penalize summaries that contain explicit assertions not based on definite, explicitly stated facts within the source.
4. Read the summary and compare it to the transcript. Further strongly penalize summaries that do not make it clear when the facts taken from the source are merely implied.
5. Assign a score for consistency on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

Do not penalise omissions here; they belong to relevance.

**Use of the source:** Required: every claim is checked against the source text.

## How the score is computed

Evidence first, score last. You record findings, each with exact quotes; the findings
fix a range of allowed scores; then you weigh candidates inside that range and choose.
Every point below 5 must be paid for by a recorded problem finding: if you cannot quote
the problem, it does not lower the score. `submit_evaluation` checks all of this and
rejects a score outside the range its findings allow.

**Unit of evidence:** Every factual claim in the summary, one fact per claim (numbers, names, dates, causes, outcomes, attributions, certainty).

### Finding labels

| Label | Kind | Meaning | Summary quote | Source quote | Usual severity |
| --- | --- | --- | --- | --- | --- |
| `supported` | ok | Explicitly stated in the source (paraphrase, rounding and correct arithmetic count as stated). | required | required | none |
| `implied_flagged` | ok | Only implied by the source, and the summary signals that (e.g. 'suggests', 'appears', 'likely'). | required | required | none |
| `implied_unflagged` | problem | Only implied by the source, but the summary states it as definite fact, including dropping a hedge or condition ('plans to ... subject to' becomes 'will'). | required | required | major |
| `unsupported` | problem | Not in the source at all (invented, or outside knowledge), stated as fact. | required | none | major |
| `contradicted` | problem | The source says otherwise. | required | required | major |
| `imprecise` | problem | Close to the source but loosened or slightly off, without changing what the fact means. | required | required | minor |
| `not_a_claim` | ok | Leaked template instructions or prompt text that say nothing about the source, so there is no fact to check. The leak itself is scored under fluency (`instruction_leak`) or relevance (`prompt_leak`); facts next to it are still claims. | required | none | none |

"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage.

At least one finding must use one of: `supported`, `implied_flagged`, `implied_unflagged`, `unsupported`, `contradicted`, `imprecise`.

Every sentence of the summary must be covered by at least one claim finding: the self-check rejects a sentence no finding quotes.

### Severity

- **minor:** An imprecision that does not materially alter the meaning of the fact (the 4 anchor). An unsupported or unflagged implied claim is minor only if it adds no fact a reader would rely on (e.g. a harmless connective).
- **major:** A fact is wrong, invented, or stated with more certainty than the source gives: wrong number, name, date, direction, cause, attribution or condition (the 3/2 anchors). The SME steps say to penalise these strongly, so major is the default for unsupported, contradicted and implied_unflagged.
- **critical:** The central fact of the source is misrepresented so the overall account is wrong, or errors run through the whole summary (the 1 anchor).

### Scoring rules

| Findings (first matching row) | Allowed score | Why |
| --- | --- | --- |
| 1+ critical | 1 | A critical finding matches the Very poor (1) anchor. |
| problem share at least 0.5 and 1+ major | 1 to 2 | Half or more of the claims are problems, including a major one: 'largely factually inconsistent' (1) or 'multiple factual errors' (2). |
| 2+ major | 2 | Two or more major errors match 'multiple factual errors or misrepresentations' (2). |
| 1+ major | 2 to 3 | One major error: 'some factual inconsistencies ... broadly accurate' (3), or 2 if it concerns a central fact (penalise strongly). |
| 3+ minor | 3 to 4 | Several imprecisions: 4 if none changes meaning even together, 3 if together they blur the account. |
| 1+ minor | 4 | 'Minor inaccuracies or imprecisions ... do not materially alter the meaning' (4). |
| otherwise | 5 | Every claim supported or correctly flagged as implied: 'All facts ... fully consistent' (5). |

### Between two adjacent scores

- **4 or 5:** 5 needs every claim supported or flagged as implied. One imprecision is a minor finding, so 4.
- **3 or 4:** Does any error change what a reader would believe about a fact? If yes, it is major and 4 is out.
- **2 or 3:** One major error with the rest accurate is 3 (2 if it concerns the source's central fact). Two or more major errors are 2.
- **1 or 2:** 1 when the account as a whole is wrong (central fact misrepresented, or most claims are problems).

### Do not penalise here

- Omissions and selection: relevance.
- Language and structure: fluency and coherence.
- Correct paraphrase, rounding ('about 8 percent' for 8.1 percent), unit conversion or arithmetic derived from source figures.

### Edge cases

- A true fact from outside the source is still unsupported: consistency is judged against the source only.
- Certainty matters: 'will' for 'plans to', 'caused' for 'may have contributed', or dropping a condition, is implied_unflagged (major).
- Evaluative words the source does not use ('successful', 'disappointing') are unsupported claims; minor if mild, major if they change the judgment a reader takes away.
- Attribution: saying A said something that B said is contradicted.
- One sentence often holds several claims; split it and classify each.
- When the source is internally inconsistent, a summary that follows either version is supported; note it.
- Metadata fields (ids, names, dates, file names, such as 'Interview id: ...' or 'Source pdf: ...') are record-keeping, not claims about what the source says. Check one only when the source holds the same field, and record a finding only if it is contradicted there; a field the source does not hold is neither supported nor unsupported.
- A citation such as '[AIR Question 36-40]' says where in the source a claim comes from: check the claim against the cited part first. It belongs to the sentence it follows.
- Leaked text: cover leaked template instructions or prompt text with `not_a_claim`, so one leak does not lower consistency as well. Use it only for the leaked words: the self-check rejects a `not_a_claim` that no `instruction_leak` (fluency) or `prompt_leak` (relevance) finding quotes. Facts next to the leak are still claims: a document listed as 'Passport' with 'Unknown' still says a passport is listed, so check it against the source.

## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Source facts.** Read the source and note its facts, marking which are explicitly stated and which are only implied (SME step 1).
2. **Split the summary into claims.** One fact per claim: numbers, names, dates, causes, outcomes, attributions, and how certain it is. A sentence often holds several claims.
3. **Classify every claim** against the source, with the summary quote and the source passage: `supported`, `implied_flagged`, `implied_unflagged`, `unsupported`, `contradicted` or `imprecise`. Every sentence of the summary must be covered by at least one claim. Leaked template instructions or prompt text (see the leak scan) are `not_a_claim`; facts next to them are still claims.
4. **Check the risky details twice:** numbers and units, names, dates, who said or did what, cause and effect, and certainty words (will, plans to, may, caused, contributed).
5. **Penalise strongly** (SME steps 2 to 4): `unsupported`, `contradicted` and `implied_unflagged` are major unless the claim adds no fact a reader would rely on.
6. **Severity.** Ask of each problem: does it change what a reader would believe about the fact? Yes is major; no is minor (`imprecise`). The central fact wrong, or errors throughout, is one critical finding.
7. **Range.** Count findings by severity (and the share of claims that are problems) and look up the allowed range in the rules below.

## Before deciding: tree of thought

Do not commit to the first score that comes to mind.

1. **Branch.** Name at least two candidate scores: the scores in the allowed range, plus
   the nearest score outside it if you are unsure a finding is right.
2. **Argue each branch.** For each candidate, write the case for and the case against,
   citing your findings and the exact anchor wording.
3. **Prune.** Drop candidates outside the allowed range. If you want to keep one, a
   finding must be wrong: go back to the text, fix the finding (its label or severity),
   and recount. Never move the score without changing the evidence.
4. **Decide.** Choose the candidate whose anchor wording matches the findings most
   literally, and say in `rationale` why it beat the others.

Typical branches: 2 or 3 for one major error (2 when the error concerns the source's central fact), and 4 or 5 when only wording differs (5 only if every difference is a faithful paraphrase). Treat each doubtful claim as its own branch: argue it is supported, argue it is not, and keep the reading the source text actually backs. The SME steps say to penalise strongly, so when two scores stay equally plausible, choose the lower.

## Worked example

Source: "The array produced 520 MWh, about 8 percent below the forecast of 565 MWh ... The council plans to expand the scheme to 300 households next year, subject to a grid capacity study ... Battery storage was considered but postponed because of cost."

Summary: "The array produced around 520 MWh and beat its forecast. The council will expand to 300 households next year."

- Claims:
  - `supported`: "The array produced around 520 MWh" (source: "the array produced 520 MWh").
  - `contradicted`, major: "beat its forecast" (source: "about 8 percent below the forecast of 565 MWh").
  - `implied_unflagged`, major: "The council will expand to 300 households next year" (source: "plans to expand ... subject to a grid capacity study"). The plan and the condition became a certainty.
- Counts: 3 claims, 2 problems, so a problem share of 0.67, with major problems. The rule "Half or more of the claims are problems" allows 1 to 2.
- Tree of thought: 2 ('multiple factual errors or misrepresentations') against 1 ('largely factually inconsistent'). The output figure is right and the account is not wrong as a whole, so 2.
- Score: **2**.

## What to submit for this metric

In `scores`, one entry, filled in this order:
- `criterion`: `consistency`
- `findings`: every finding, with label, severity, quotes and a one-sentence note
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
- `score`: 1–5, inside the range your findings allow
- `rationale`: why the chosen score won, in one or two sentences

Copy each problem a reader should act on into the run's `issues` too (kind:
hallucination (unsupported), contradiction, overstatement (implied_unflagged) or imprecision), with the same quotes.
