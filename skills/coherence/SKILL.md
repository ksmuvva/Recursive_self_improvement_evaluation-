---
name: coherence
description: Use to score a summary's Coherence (structure, logical order and flow of the summary itself) on the SME 1-5 rubric: record quoted structural findings, apply the scoring rules, weigh candidate scores, then decide.
---

# Coherence (SME metric)

Coherence is the collective quality of all sentences. It is one of the four SME metrics that end users score
summaries on. The SME wording below is fixed and quoted exactly; the rest of this skill
says how to apply it so that the same summary gets the same score every time. The
machine-readable version is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Coherence(1-5): The summary has a clear and logical structure, with ideas presented in a well-organised and easy-to-follow manner. Sentences and paragraphs flow logically, and the document reads as a coherent whole. This assessment is based solely on the structure and internal organisation of the summary itself and does not require reference to the interview transcript.

## Score anchors (SME)

- **1 – Very poor:** The summary has little or no coherent structure. Ideas are disjointed or fragmented, significantly impairing readability.
- **2 – Poor:** The summary lacks a clear logical structure. Ideas are poorly ordered or weakly connected, making the document difficult to follow in places.
- **3 – Adequate:** The summary has a basic structure, but transitions between ideas may be unclear or uneven. Some reordering or tightening would improve coherence.
- **4 – Good:** The summary is generally well structured and easy to follow. Minor issues with flow or organisation may be present but do not disrupt overall coherence.
- **5 – Very good:** The summary has a clear, logical, and well-organised structure throughout. Ideas flow naturally, with effective sequencing of sentences and paragraphs, and the document reads as a coherent whole.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## SME assessment steps

1. Read the transcript carefully and identify the main topic and key points.
2. Read the summary and compare it to the transcript. Check if the summary covers the main topic and key points of the transcript, and if it presents them in a clear and logical order.
3. Assign a score for coherence on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

The SME criteria say coherence is judged on the summary alone, while the SME steps mention the transcript. The transcript is used only to know the topic; the score reflects structure and flow, not coverage (that is relevance).

**Use of the source:** Read the source only to know the main topic (SME step 1). The SME steps also mention coverage; coverage is scored under relevance, so it does not change the coherence score.

## How the score is computed

Evidence first, score last. You record findings, each with exact quotes; the findings
fix a range of allowed scores; then you weigh candidates inside that range and choose.
Every point below 5 must be paid for by a recorded problem finding: if you cannot quote
the problem, it does not lower the score. `submit_evaluation` checks all of this and
rejects a score outside the range its findings allow.

**Unit of evidence:** Structural problems in the summary: places where order, links between ideas, or the sense of a whole break down.

### Finding labels

| Label | Kind | Meaning | Summary quote | Source quote | Usual severity |
| --- | --- | --- | --- | --- | --- |
| `ordering` | problem | An idea is out of logical order (e.g. an outcome before its cause, a detail before the point it qualifies, a point that belongs with an earlier group). | required | none | minor |
| `transition` | problem | The move from one idea to the next is abrupt or unexplained; the link a reader needs is missing. | required | none | minor |
| `reference` | problem | A pronoun or reference ('this', 'they', 'the scheme') has no clear referent in the summary. | required | none | minor |
| `fragmentation` | problem | An idea stands alone, disconnected from the rest, so the summary reads as a list of fragments rather than a whole. | required | none | major |
| `internal_contradiction` | problem | Two parts of the summary contradict each other (judged inside the summary, whatever the source says). | required | none | major |

"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage.

### Severity

- **minor:** A reader notices the bump but follows without re-reading (the 4 anchor: 'minor issues with flow or organisation ... do not disrupt').
- **major:** A reader has to re-read or reconstruct the link to follow this part (the 3/2 anchors: 'transitions unclear', 'difficult to follow in places').
- **critical:** There is no evident organising principle at all; the summary is disjointed throughout (the 1 anchor).

Examples of **minor**:

- The same review point (the naming of the feared person) appears in two sections in almost the same words: the grouping breaks, but nothing has to be re-read (ordering, minor).
- 'The Applicant then left Niger, later staying in Agadaz for three days before departure': the order of two travel stops is unclear in one sentence, but each section can be followed on first reading (ordering, minor).
- A review note ends with 'The transcript does not resolve this ambiguity' after naming two things: the reader can tell from the note what is meant (reference, minor).

Examples of **major**:

- The cause of an outcome is given two paragraphs after the outcome, with nothing linking them, so the reader has to search back to connect them.
- Two sections give the events in conflicting orders, so the reader cannot tell what happened first without re-reading both.

### Scoring rules

| Findings (first matching row) | Allowed score | Why |
| --- | --- | --- |
| 1+ critical | 1 | A critical finding matches the Very poor (1) anchor. |
| 2+ major | 2 | Two or more major problems match the Poor (2) anchor; if they dominate the summary, record a critical finding instead. |
| 1+ major | 2 to 3 | One major problem: Adequate (3), or Poor (2) if it sits at the heart of the summary. |
| 3+ minor | 3 to 4 | Several minor problems: Good (4) if they stay minor taken together, Adequate (3) if together they affect the reading. |
| 1+ minor | 4 | One or two minor problems match the Good (4) anchor ('minor issues ... may be present'). |
| otherwise | 5 | No problem found: the Very good (5) anchor applies. To score lower, record the finding that justifies it. |

### Between two adjacent scores

- **4 or 5:** 5 needs a structure you could name (chronological, problem then outcome, by theme) that holds from start to end, with every step linked. Any bump a reader notices is a minor finding, so 4.
- **3 or 4:** Would a reader need to re-read anywhere to follow? If yes, that is a major finding and 4 is out. If every bump is followable on first reading, 4.
- **2 or 3:** 3 still has a basic structure you can name, with one weak spot. 2 has no clear structure, or two or more places where the reader loses the thread.
- **1 or 2:** 1 only when you cannot name any organising principle and the parts do not connect at all; record that as one critical finding.

### Do not penalise here

- Grammar, spelling, wording: fluency.
- Missing or unimportant content: relevance. A short summary can be perfectly coherent.
- Facts that disagree with the source: consistency. (A contradiction between two parts of the summary itself is coherence.)
- Order that differs from the source's order, if the summary's own order is logical.
- Bullet points or headings, if they group ideas logically.
- Leaked template instructions or prompt text: fluency (`instruction_leak`) and relevance (`prompt_leak`).
- Restatement that the template's fixed sections call for: the same fear or event given in 'Basis of claim' and again in 'Current fear of harm', 'Background' or 'Future fear', when each section is in a sensible order on its own. Each section is meant to stand alone, so this is the template's structure, not an idea out of order; repeated content is a relevance matter (one minor `redundant` finding at most). Still an `ordering` finding: a review point repeated across sections, content placed in the wrong section, or an order inside a section that a reader has to untangle.

### Edge cases

- One-sentence summary: judge the order and linking of its clauses; it can score 5.
- Bulleted summary: the bullets need a sensible order and grouping, not prose transitions.
- A summary that ends abruptly mid-thought: transition or fragmentation, major if the last point is left hanging.
- The same idea in two separated places breaks the grouping: ordering. (Repeating content is also a relevance matter; do not count it twice here.) Exception: the template's own section-by-section restatement (see do_not_penalise).
- Template structure: a summary laid out in fixed sections (basis of claim, fear of harm, what happened, relocation, ...) each ending with a 'Potential Review' note is organised by that template. The review notes are part of the structure, not ordering or transition problems.
- A review point repeated across sections is one minor ordering finding in total, not one per section. A finding that quotes only review-note text is at most minor (the self-check enforces this).

### Calibration (checked by the self-check)

How severity is kept in line with human scoring. These checks never change what a metric means: they stop a slip being scored as a serious error, and stop text that is not content (review notes, notices, file banners) from lowering a score. The anchors are human-scored cases to compare against. The self-check (src/rsi_eval/self_check.py, calibration_problems) enforces every rule here except the anchors.

- **Reader impact.** Every major or critical problem finding ends its note with `Reader impact:` and what it changes for the reader. Say what a reader relying on the summary would now believe or decide differently. If nothing a reader relies on changes, lower the finding to minor.
- **Review notes.** A review note runs from its marker (`Potential Review\s*:`) to the end of its line. A problem finding that quotes only review-note text is at most minor. Review notes ask the reader to check something; they are not facts a reader relies on. Lower the finding to minor, or, in consistency, label the note's judgment `review_note`.

#### Calibration anchors (human-scored)

Compare your findings and severities with these before deciding. A summary like the one described, with findings like these, scores the same.

- **Run1 of Source-1212-0099-0496-5982 (synthetic asylum interview, 125 questions; template summary with a 'Potential Review' note per section). Scored by hand with this rubric; human reviewers also passed it.** Score **4**.
  - ordering, minor: the naming review appears in both basis_of_claim and fear_of_harm in almost the same words.
  - Why: The template's sections give a structure that holds from start to end; nothing has to be re-read. The Agadaz sentence is at most a second minor ordering slip, not a major one.

## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Topic.** Skim the source only to name its main topic in one sentence (SME step 1). Do not judge coverage here.
2. **Outline.** List the summary's ideas in the order they appear, one short line each.
3. **Organising principle.** Name the principle that orders them (chronological, problem then outcome, general then specific, by theme). If you cannot name one, that is a `fragmentation` finding, and possibly critical.
4. **Order.** Walk the outline: flag each idea that breaks the principle as `ordering`.
5. **Links.** For each move from one idea to the next, ask whether the connection is stated or obvious. Flag abrupt jumps as `transition` and unclear pronouns or references as `reference`.
6. **Whole.** Does it read as one piece, with no part contradicting another? Flag isolated ideas as `fragmentation` and clashes as `internal_contradiction`.
7. **Severity.** For each finding, apply the re-read test: noticed but followed at once is minor; must re-read or reconstruct the link is major. For each major, write what it changes for the reader after 'Reader impact:'; if you cannot, it is minor. Template sections and their review notes are the structure, not problems.
8. **Range.** Count findings by severity and look up the allowed range in the rules below.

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

Typical branches: a choppy but complete summary sits between 3 (transitions unclear) and 4 (minor issues that do not disrupt). The re-read test settles it: if a reader must re-read anywhere, one finding is major and 4 is out of range.

## Worked example

Summary: "Output was 8% under forecast. The pilot connected 120 households. Low-income homes saved 22%. Cloudy weather was to blame. Expansion is planned."

- Outline: output, connection, savings, cause of the output shortfall, expansion.
- Principle: roughly setup, results, next steps, but the cause of the shortfall is separated from the shortfall by two unrelated sentences.
- Findings:
  - `ordering`, major: "Cloudy weather was to blame" sits two sentences after the shortfall it explains, so the reader must look back to see what it refers to. Reader impact: the reader cannot tell what caused the shortfall without re-reading.
  - `ordering`, minor: "Output was 8% under forecast" comes before the pilot is introduced.
  - `transition`, minor: "Expansion is planned." follows with no link.
- Counts: 1 major, 2 minor. The rule "One major problem" allows 2 to 3.
- Tree of thought: 3 (basic structure, one weak spot) against 2 (no clear structure). A principle can still be named, so 3.
- Score: **3**.

## What to submit for this metric

In `scores`, one entry, filled in this order:
- `criterion`: `coherence`
- `findings`: every finding, with label, severity, quotes and a one-sentence note
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
- `score`: 1–5, inside the range your findings allow
- `rationale`: why the chosen score won, in one or two sentences

Copy each problem a reader should act on into the run's `issues` too (kind:
incoherence), with the same quotes.
