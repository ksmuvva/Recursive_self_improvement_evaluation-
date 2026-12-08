---
name: fluency
description: Use to score a summary's Fluency (grammar, spelling and syntax) on the SME 1-5 rubric: record each quoted language error and any instruction leak (template guidance copied into the summary), apply the scoring rules, weigh candidate scores, then decide.
---

# Fluency (SME metric)

Fluency is the quality of the summary in terms of grammar, spelling and syntax. It is one of the four SME metrics that end users score
summaries on. The SME wording below is fixed and quoted exactly; the rest of this skill
says how to apply it so that the same summary gets the same score every time. The
machine-readable version is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Fluency(1-5): The language used in the summary is fluent, grammatically well-structured, and free from spelling errors. You do not need to refer to the interview transcript, just judge the summary.

## Score anchors (SME)

- **1 – Very poor:** The summary lacks fluency. Pervasive language errors and poor structure significantly impede understanding and readability.
- **2 – Poor:** The summary has frequent grammatical, spelling, or structural issues. Sentence construction is often unclear, making the text difficult to read in places.
- **3 – Adequate:** The summary is understandable, but the language is occasionally awkward or repetitive. Some grammatical or spelling errors are present and may slightly affect readability.
- **4 – Good:** The summary is generally fluent and well written. Minor issues with wording, flow, or grammar may be present but do not impede understanding.
- **5 – Very good:** The summary is exceptionally fluent. Language is clear, concise and well-structured throughout, with no spelling or grammatical errors. It reads smoothly and is immediately easy to understand.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## SME assessment steps

1. Read the summary and evaluate its fluency based on the given criteria.
2. Assign a score for fluency on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

**Use of the source:** Do not read the source for fluency (SME criteria: 'just judge the summary'). The one exception is the leak check: code compares suspected leak text with the source and gives you the result (the leak scan), not the source.

## How the score is computed

Evidence first, score last. You record findings, each with exact quotes; the findings
fix a range of allowed scores; then you weigh candidates inside that range and choose.
Every point below 5 must be paid for by a recorded problem finding: if you cannot quote
the problem, it does not lower the score. `submit_evaluation` checks all of this and
rejects a score outside the range its findings allow.

**Unit of evidence:** Language errors in the summary, each distinct error counted once.

### Finding labels

| Label | Kind | Meaning | Summary quote | Source quote | Usual severity |
| --- | --- | --- | --- | --- | --- |
| `grammar` | problem | Agreement, tense, article, preposition or other grammatical error. | required | none | minor |
| `spelling` | problem | Misspelled word (including wrong homophones such as 'their'/'there'). | required | none | minor |
| `punctuation` | problem | Punctuation that is wrong or that changes or obscures the reading (comma splices, missing full stops). | required | none | minor |
| `syntax` | problem | Sentence construction is broken, run-on or so convoluted that the meaning is unclear. | required | none | major |
| `word_choice` | problem | Awkward, wrong or unidiomatic word or phrase. | required | none | minor |
| `repetition` | problem | The same word or phrasing repeated so that the language reads clumsily. | required | none | minor |
| `instruction_leak` | problem | Text written for the summary writer, not the reader, copied into the summary instead of being carried out: template or field guidance ('briefly note what was missing'), an unfilled placeholder ('[insert date]', '{name}', 'Click or tap here to enter text.'), or a fallback rule echoed as a value. Not a leak if the source contains the same words. | required | none | minor |

"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage.

### Severity

- **minor:** The error is visible but the sentence is understood at once (the 4 anchor: 'minor issues ... do not impede understanding').
- **major:** The reader has to work out what the sentence means, or the error makes it ambiguous (the 3/2 anchors).
- **critical:** Errors are pervasive and understanding is significantly impeded across the summary (the 1 anchor).

Examples of **minor**:

- 'there was no effective police or soldiers in the village' (agreement: 'were'): understood at once (grammar, minor).
- 'threatened to kill the Applicant wherever they found him' (switch from 'the Applicant' to 'him' in one sentence) (word_choice, minor).
- 'as the place stayed for three months' (needs 'where he stayed') (word_choice, minor).

Examples of **major**:

- A sentence whose subject or object cannot be worked out on first reading, e.g. 'The man told the mother he would kill him which he had left' (syntax, major).

### Scoring rules

| Findings (first matching row) | Allowed score | Why |
| --- | --- | --- |
| 1+ critical | 1 | A critical finding matches the Very poor (1) anchor. |
| 8+ minor | 2 to 3 | Frequent errors (eight or more) match 'frequent grammatical, spelling, or structural issues' (2) or 'some errors present' (3), even if each one is minor. |
| 2+ major | 2 | Two or more major problems match the Poor (2) anchor; if they dominate the summary, record a critical finding instead. |
| 1+ major | 2 to 3 | One major problem: Adequate (3), or Poor (2) if it sits at the heart of the summary. |
| 5+ minor | 3 to 4 | Five to seven minor problems: Good (4) if they stay minor taken together, Adequate (3) if the language is 'occasionally awkward or repetitive' enough to slow the reading. Up to four minor slips in a long summary match the Good (4) anchor. |
| 1+ minor | 4 | One to four minor problems match the Good (4) anchor ('minor issues ... may be present'). |
| otherwise | 5 | No problem found: the Very good (5) anchor applies. To score lower, record the finding that justifies it. |

### Between two adjacent scores

- **4 or 5:** 5 means no spelling or grammatical error in the summary's sentences and nothing that slows the reading: you read every sentence and found nothing to record. One real error (a typo, a missing article in a sentence) is a minor finding, so 4. Template field oddities and wording preferences are not errors (see do_not_penalise and edge cases).
- **3 or 4:** 3 when the language is 'occasionally awkward or repetitive' with several errors, or one sentence whose meaning has to be worked out. 4 when every sentence is understood at once.
- **2 or 3:** 2 when errors are frequent or sentence construction is often unclear. 3 when the summary is understandable with some errors.
- **1 or 2:** 1 only when errors are pervasive and the summary is hard to understand as a whole; record that as one critical finding.

### Do not penalise here

- Order and organisation of ideas: coherence.
- Content choices or facts: relevance and consistency.
- Terms, names and abbreviations copied from the source.
- A consistent, deliberate note or bullet style (e.g. 'Output: 520 MWh, 8% under forecast').
- System, developer or role prompt text, or scaffolding, revealed in the summary: relevance (`prompt_leak`).
- A consistent formal attribution style: repeating 'The Applicant said ...' at the start of sentences, or writing 'the Applicant' where a pronoun would also work. It is deliberate and keeps attribution clear; it is neither `repetition` nor `word_choice`.
- Citations and their spacing ('[AIR Question 67- 76]', the same citation repeated), and punctuation where a field label meets its value ('Witness statement.:'): formatting from the template or file conversion, not language errors.
- Field values in a template's 'Label: value' entries (document and evidence lists, 'No ... found' fallbacks, status lines such as 'Outstanding evidence: ...'): a label repeated as its own value ('Application registration card (ARC): Application registration card (ARC)'), noun-stack word order ('No partner or children in the UK details found') and the field's fixed wording come from the template, not the summary's prose. Judge fluency on the sentences; record at most one minor finding for all such field oddities together, and none if each field is understood at once.

### Edge cases

- The same error repeated (e.g. one word misspelled three times) is one finding; note the repetition in the finding.
- British and American spelling are both correct; mixing them within the summary is at most one minor finding.
- Long but correct sentences are not errors; a sentence too convoluted to follow on first reading is syntax.
- Formatting debris from file conversion (stray line breaks, page numbers) is not a language error.
- Instruction leak: record one `instruction_leak` per leaked passage, quoting the leaked words and not a fair value next to them (in 'Unknown and briefly note what was missing', quote 'briefly note what was missing'). The same instruction leaked into several fields is one finding; name the fields in the note. Minor when the reader still gets the answer ('Unknown and briefly note what was missing': 'Unknown' is the answer) or the leak is a short fragment; major when the instruction is the whole value or sentence, so the reader gets no content, or it breaks the sentence so its meaning has to be worked out; critical when template text runs through the summary (several sections left as unfilled template).
- A plain 'Unknown', 'None', 'Not stated' or 'N/A' that fairly answers a field is a value, not a leak. Headings and field labels from the summary format are not leaks.
- Before recording an instruction leak, it is checked against the source: if the source contains the same words (an interviewer reading out a form, a source that is itself a template), it is not a leak. You are given the code leak scan, which says which suspects the source contains; the self-check rejects an `instruction_leak` whose quote is in the source.
- Repeated template phrases in review notes ('This may warrant review.' at the end of each note) are the template's wording: at most one minor `repetition` finding for the whole summary.
- A finding names an error, not a better alternative. If a sentence is grammatical and understood at once and the note can only say another wording 'would read more naturally', record nothing: the 5 anchor asks for no spelling or grammatical errors and smooth reading, not for the best possible wording.

### Calibration (checked by the self-check)

How severity is kept in line with human scoring. These checks never change what a metric means: they stop a slip being scored as a serious error, and stop text that is not content (review notes, notices, file banners) from lowering a score. The anchors are human-scored cases to compare against. The self-check (src/rsi_eval/self_check.py, calibration_problems) enforces every rule here except the anchors.

- **Reader impact.** Every major or critical problem finding ends its note with `Reader impact:` and what it changes for the reader. Say what a reader relying on the summary would now believe or decide differently. If nothing a reader relies on changes, lower the finding to minor.
- **Review notes.** A review note runs from its marker (`Potential Review\s*:`) to the end of its line. A problem finding that quotes only review-note text is at most minor. Review notes ask the reader to check something; they are not facts a reader relies on. Lower the finding to minor, or, in consistency, label the note's judgment `review_note`.

#### Calibration anchors (human-scored)

Compare your findings and severities with these before deciding. A summary like the one described, with findings like these, scores the same.

- **Run1 of Source-1212-0099-0496-5982 (synthetic asylum interview, 125 questions; template summary with a 'Potential Review' note per section). Scored by hand with this rubric; human reviewers also passed it.** Score **4**.
  - word_choice, minor: 'the group had threatened to kill the Applicant wherever they found him' (switch to 'him').
  - grammar, minor: 'there was no effective police or soldiers in the village'.
  - Why: Two slips, each understood at once. Not penalised: the repeated 'The Applicant said ...' attribution style, the [AIR Question N] citations and their spacing, and terms copied from the transcript ('next head to the land', 'Agadaz').
- **LLM_API_Output Run1 of Source-1212-0099-0612-7804 (synthetic Vietnamese asylum interview; political claim, Brotherhood of Democracy; about 48 claims). Human reviewers scored 4/5/4/5 (coherence, fluency, relevance, consistency); the manual scoring with this rubric gave 4/4/4/4; the agent gave 4/4/3/2 before this calibration.** Score **4**.
  - grammar, minor: 'sent summons to her' (missing article).
  - Why: The narrative reads smoothly. Not penalised: 'Application registration card (ARC): Application registration card (ARC)', 'No partner or children in the UK details found' and 'Outstanding evidence records ...' are template field values, and 'would read more naturally' notes are preferences. One real grammar slip holds it at 4; with none, 5 (as the humans gave).

## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Read every sentence once, in order.** Do not read the source (the SME criteria say to judge the summary alone).
2. **Record each distinct error** as a finding with the exact words: `grammar`, `spelling`, `punctuation`, `syntax`, `word_choice` or `repetition`. The same error repeated is one finding.
3. **Look for instruction leaks.** Read the leak scan you were given, then read every field value and sentence for text addressed to the writer instead of the reader: placeholders, 'briefly note ...', 'if unknown, write ...'. Record each confirmed one as `instruction_leak`, quoting the leaked words; drop any suspect the scan says the source contains. Prompt or role text belongs to relevance (`prompt_leak`), not here.
4. **Re-read for awkwardness.** Read the summary again, this time only for clumsy or repetitive phrasing the first pass let through.
5. **Severity.** Understood at once despite the error is minor; the reader has to work out the meaning is major; errors everywhere that impede understanding overall is one critical finding. A consistent 'The Applicant said ...' attribution style, citations and their spacing are not errors.
6. **Range.** Count findings by severity and look up the allowed range in the rules below.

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

Typical branches: 4 or 5 for clean text (5 only if you recorded no error after two passes), and 3 or 4 for text with a few slips (3 when the language is 'occasionally awkward or repetitive' and the errors together slow the reading).

## Worked example

Summary: "The pilot have connected 120 households. Over the year it's output was 520 MWh, which was below forecast, which was due to a cloudy autumn, which reduced generation."

- Findings:
  - `grammar`, minor: "The pilot have connected" (agreement).
  - `spelling`, minor: "it's output" (should be "its").
  - `syntax`, major: "which was below forecast, which was due to a cloudy autumn, which reduced generation": a chain of 'which' clauses the reader has to untangle. Reader impact: the reader has to work out what was below forecast and why.
- Counts: 1 major, 2 minor. The rule "One major problem" allows 2 to 3.
- Tree of thought: 3 ('understandable, but occasionally awkward', 'some errors') against 2 ('frequent ... issues', 'often unclear'). Only one sentence is hard, so 3.
- Score: **3**.

## What to submit for this metric

In `scores`, one entry, filled in this order:
- `criterion`: `fluency`
- `findings`: every finding, with label, severity, quotes and a one-sentence note
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
- `score`: 1–5, inside the range your findings allow
- `rationale`: why the chosen score won, in one or two sentences

Copy each problem a reader should act on into the run's `issues` too (kind:
fluency, or instruction_leak for a leaked instruction), with the same quotes.
