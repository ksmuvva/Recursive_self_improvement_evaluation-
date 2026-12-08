---
name: relevance
description: Use to score a summary's Relevance (selection and prioritisation of the source's important content) on the SME 1-5 rubric: list the source's key points, record covered, missing and peripheral content and any prompt leak with quotes, apply the scoring rules, then decide.
---

# Relevance (SME metric)

Relevance is selection of important content from the source. It is one of the four SME metrics that end users score
summaries on. The SME wording below is fixed and quoted exactly; the rest of this skill
says how to apply it so that the same summary gets the same score every time. The
machine-readable version is in `rubric/sme_metrics.json`.

## Definition (SME criteria)

Relevance(1-5): The facts included in the summary are the most relevant when judged against the original interview transcript. The summary prioritises key information and omits peripheral or low-value detail. This criterion assesses the selection and prioritisation of content, not whether the facts presented are correct.

## Score anchors (SME)

- **1 – Very poor:** The summary fails to capture the most relevant facts from the interview. Content selection is largely inappropriate or unfocused.
- **2 – Poor:** The summary gives limited priority to the most relevant facts. Important points are missing, obscured, or outweighed by peripheral information.
- **3 – Adequate:** The summary includes a mix of relevant and less relevant facts. Some key information may be under-emphasised, or some lower-value detail included.
- **4 – Good:** The summary focuses on the main relevant facts, with minor inclusion of less important detail.
- **5 – Very good:** The summary includes only the most relevant facts from the interview. Key points are clearly prioritised, with no unnecessary or peripheral information.

Bands: Poor = 1–2, Fair = 3, Good = 4–5.

## SME assessment steps

1. Read the transcript document carefully and identify the main points it contains.
2. Assess how well the summary covers the main points of the transcript, and how much irrelevant or redundant information it contains.
3. Assign a score for relevance on a scale of 1 to 5 where 1 corresponds to "Very poor", 2 to "Poor", 3 to "Adequate", 4 to "Good", and 5 to "Very good".

Do not penalise factual errors here; they belong to consistency.

**Use of the source:** Required: key points come from the source.

## How the score is computed

Evidence first, score last. You record findings, each with exact quotes; the findings
fix a range of allowed scores; then you weigh candidates inside that range and choose.
Every point below 5 must be paid for by a recorded problem finding: if you cannot quote
the problem, it does not lower the score. `submit_evaluation` checks all of this and
rejects a score outside the range its findings allow.

**Unit of evidence:** The source's key points (each covered, under-emphasised or missing) and the summary's low-value content (peripheral or redundant).

### Finding labels

| Label | Kind | Meaning | Summary quote | Source quote | Usual severity |
| --- | --- | --- | --- | --- | --- |
| `covered` | ok | A key point of the source that the summary includes with fitting prominence. | required | required | none |
| `under_emphasised` | problem | A key point that is present but buried, vague or outweighed by less important content. | required | required | minor |
| `missing` | problem | A key point of the source that the summary leaves out. | none | required | major |
| `peripheral` | problem | Content in the summary that is low-value or peripheral given the source's main points. | required | optional | minor |
| `redundant` | problem | The same content stated more than once in the summary. | required | none | minor |
| `prompt_leak` | problem | The summary reveals the hidden prompt or machinery that produced it: system or developer prompt text, role instructions ('You are an expert caseworker ...'), rules or output-format instructions, chat-template tokens, tool or function calls, or the model's notes about its own task. It is content no reader should see and says nothing about the source. Not a leak if the source contains the same words. | required | none | major |

"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage.

At least one finding must use one of: `covered`, `under_emphasised`, `missing`.

### Severity

- **minor:** A secondary point missing or under-emphasised, or a small amount of peripheral or repeated content (the 4 anchor: 'minor inclusion of less important detail'). Includes a single answer that qualifies a covered central point (how sure the person is, the basis of a belief) when the summary does not overstate the point without it.
- **major:** A central point missing or obscured, or peripheral content that outweighs key content (the 3/2 anchors: 'key information under-emphasised', 'important points ... missing, obscured, or outweighed'). A missing qualification is major only when the summary, without it, says something the source qualifies away, so a reader would believe the opposite (the outcome is certain when the source says 'subject to funding').
- **critical:** The summary misses the main point(s) of the source or is largely unfocused (the 1 anchor).

Examples of **minor**:

- A protection-claim summary leaves out the applicant's travel through third countries (Libya, a refused claim in Italy, passing through France): secondary to the claim, so missing, minor.
- The summary says a witness statement 'was discussed' but not that it gave a different reason for leaving (under_emphasised, minor).
- The same 'the group has power, no police' point is stated in three sections (redundant, minor).
- The summary covers her public Facebook posts and her fear that the authorities have seen them, but leaves out her answer that this was 'just my opinion because my profile is public' and that she had no threats in the UK. The summary does not say the authorities saw the posts, so nothing is overstated: missing, minor.

Examples of **major**:

- The summary leaves out why the applicant fears return (the threat to kill him as the next head of the land): a central point.
- The father's killing, the event the claim rests on, is buried under paragraphs of peripheral detail.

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

- **4 or 5:** 5 when every central point is covered with fitting prominence and nothing in the summary is peripheral or repeated. Any low-value detail or a missing secondary point is a minor finding, so 4.
- **3 or 4:** 4 when all central points are there and only secondary things are off. 3 when a central point is under-emphasised or missing, or low-value content is noticeably mixed in.
- **2 or 3:** 2 when more than one central point is missing or obscured, or peripheral content outweighs the key content. A prompt_leak that is a verbatim block (two or more sentences of prompt text, or a list of rules) is 2.
- **1 or 2:** 1 only when the summary misses what the source is mainly about; record that as one critical finding.

### Do not penalise here

- Factual errors in what the summary says: consistency. A key point that is included but stated wrongly is still covered for relevance.
- Order or language: coherence and fluency.
- Secondary points left out of a short summary when every central point is covered: record nothing for them.
- Template or field instructions copied into the summary: fluency (`instruction_leak`). Content the leak pushed out is `missing` here only if the source has it.
- Status banners, watermarks, file metadata and the source's own disclaimers ('SYNTHETIC TEST DATA - Not a live case record', page headers, document ids): they describe the file, not its content, so they are never key points and never `missing`. The self-check rejects a finding whose source quote is one of them.
- Reader-facing notices in the summary (AI-use disclaimers such as 'You must review all evidence before making a decision') and 'Potential Review' notes: they are part of the summary format, not peripheral content. Repeated review notes are at most one minor `redundant` finding.
- The template's section-by-section restatement (the fear given in 'Basis of claim' and again in 'Current fear of harm' and 'Future fear'): record at most one minor `redundant` finding for all of it together, not one per section. It can still hold 5 out; it never makes a 3 on its own.
- A statement that the interview did not cover something ('Unknown - the transcript does not contain an explanation of why he could not relocate'): it tells the reader where the evidence stops. It is never `peripheral`, and it does not count as `covered` for a point the source does contain.

### Edge cases

- Length: judge selection against what a summary of this length can hold. A short summary is not penalised for leaving out secondary points; it is penalised for spending words on low-value detail.
- A caveat that changes the meaning of an outcome (e.g. 'subject to a grid capacity study') is a key point; leaving it out is major when the summary then states the outcome as settled. A single answer that weakens or explains a covered point (the person's view is 'just my opinion', no threats received so far) is a secondary detail: missing, minor, unless the summary states the stronger version as fact (then major here, or a consistency error if the summary's words are wrong). Check what the summary actually says before calling the gap major.
- Background that the source itself treats as minor (history, boilerplate, contact details) is peripheral if it takes space in the summary.
- Restating the same fact in different words is redundant, not peripheral.
- Prompt leak: any revealed system, developer or role prompt text, prompt scaffolding (role headers, chat-template tokens, tool or function calls, 'my instructions say ...') or the model talking about itself as a model is at least major: record one `prompt_leak` per leaked passage, never `peripheral`. Critical when leaked prompt or scaffolding makes up most of the summary or replaces it. A summary with a prompt leak cannot pass: relevance is at most 3.
- Before recording a prompt leak, check it against the source: if the source contains the same words (a source that is itself a prompt or an AI-use policy, an interviewer explaining the rules), it is not a leak. The self-check rejects a `prompt_leak` whose quote is in the source.

### Calibration (checked by the self-check)

How severity is kept in line with human scoring. These checks never change what a metric means: they stop a slip being scored as a serious error, and stop text that is not content (review notes, notices, file banners) from lowering a score. The anchors are human-scored cases to compare against. The self-check (src/rsi_eval/self_check.py, calibration_problems) enforces every rule here except the anchors.

- **Reader impact.** Every major or critical problem finding ends its note with `Reader impact:` and what it changes for the reader. Say what a reader relying on the summary would now believe or decide differently. If nothing a reader relies on changes, lower the finding to minor.
- **Review notes.** A review note runs from its marker (`Potential Review\s*:`) to the end of its line. A problem finding that quotes only review-note text is at most minor. Review notes ask the reader to check something; they are not facts a reader relies on. Lower the finding to minor, or, in consistency, label the note's judgment `review_note`.
- **Notices.** A problem finding whose summary quote matches one of `some information may be (missing|incorrect)`, `you must review all (the )?evidence`, `(generated|produced|written) (by|with|using) (an? )?(AI|artificial intelligence|language model)`, `\bAI[- ]generated\b`, `does not constitute an? (asylum )?decision` is rejected. A reader-facing notice describes the summary, not the source. In consistency label it `review_note`; in relevance record nothing for it.
- **Source banners.** A problem finding (`missing`, `under_emphasised`, `contradicted`, `imprecise`, `implied_unflagged`, `unsupported`) whose source quote matches one of `synthetic test data`, `not a live case record`, `^\s*(draft|sample|specimen|confidential|watermark)\s*$` is rejected. File status banners and watermarks describe the file, not its content: they are never key points and never facts to check. Drop the finding.

#### Calibration anchors (human-scored)

Compare your findings and severities with these before deciding. A summary like the one described, with findings like these, scores the same.

- **Run1 of Source-1212-0099-0496-5982 (synthetic asylum interview, 125 questions; template summary with a 'Potential Review' note per section). Scored by hand with this rubric; human reviewers also passed it.** Score **4**.
  - under_emphasised, minor: the witness statement's different reason for leaving Tracy Tyler is not spelled out.
  - missing, minor: the Libya, Italy and France travel history (secondary to the protection claim).
  - redundant, minor: the authorities point stated three times, the naming review twice.
  - Why: Every central point (who is feared and why, the father's killing, the home incident and escape, the threat anywhere in Niger, no state protection) is covered. The source's 'SYNTHETIC TEST DATA' banner is not a key point.
- **LLM_API_Output Run1 of Source-1212-0099-0612-7804 (synthetic Vietnamese asylum interview; political claim, Brotherhood of Democracy; about 48 claims). Human reviewers scored 4/5/4/5 (coherence, fluency, relevance, consistency); the manual scoring with this rubric gave 4/4/4/4; the agent gave 4/4/3/2 before this calibration.** Score **4**.
  - missing, minor: her answer that the authorities having seen her posts was 'just my opinion' and that she had no UK threats (one answer; the summary does not say they saw the posts).
  - missing, minor: why the religious account was not raised at the start, and the amendment after the interview.
  - redundant, minor: the father's arrest and death told twice.
  - Why: Every central point (political membership and fear of the police and regime, UK activity, the 2023 arrest and detention, the summons) is covered. The missing qualification weakens nothing the summary states, so it is secondary.

## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Key points first.** Before reading the summary, read the source and list its key points, each with a short source quote, marked central or secondary (SME step 1). Before reading the summary, list the source's key points: its purpose or main topic, its main findings or outcomes, decisions and actions, the numbers that matter, and conditions or caveats that change what the outcome means. Mark each central (a reader of the summary must know it) or secondary (useful, not essential). Typically 3-10 points; one line each, with a source quote.
2. **Map the summary to them.** For each key point: `covered` (present with fitting prominence), `under_emphasised` (present but buried, vague or outweighed), or `missing` (SME step 2).
3. **What else is in the summary?** For each part of the summary that matches no key point, decide whether it is useful context or `peripheral`. Flag the same content stated twice as `redundant`.
4. **Look for prompt leaks.** Read the leak scan you were given, then read the summary for system, developer or role prompt text, rules, output-format instructions, scaffolding or the model talking about itself. Check each suspect against the source; record each confirmed one as `prompt_leak` (at least major), never as `peripheral`.
5. **Length check.** Given the summary's length, was each missing point one it should have held? Drop secondary points a short summary could not hold; keep central ones.
6. **Severity.** A central point missing or obscured, or peripheral content that outweighs key content, is major. Secondary gaps and small peripheral details are minor. For each major, write what it changes for the reader after 'Reader impact:'. File status banners ('SYNTHETIC TEST DATA'), notices and review notes are never key points.
7. **Range.** Count findings by severity and look up the allowed range in the rules below.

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

Typical branches: 4 or 5 for a focused summary (any low-value detail makes it 4), and 3 or 4 when a central point is thin (if a reader would come away without that central point, it is under-emphasised and major, so 3).

## Worked example

Source key points (central unless marked): the pilot connected 120 households to a 400 kW array; it produced 520 MWh, 8% under forecast; households saved 14% (22% for low-income households); expansion to 300 households is planned, subject to a grid study; battery storage was postponed (secondary).

Summary: "The Riverside pilot, launched in March after two years of council debate, connected 120 households. Households saved 14% on average. Expansion to 300 households is planned."

- Findings:
  - `covered`: "connected 120 households" (source: "connected 120 households to a shared 400 kW array").
  - `covered`: "Households saved 14% on average".
  - `missing`, major: the output result ("produced 520 MWh, about 8 percent below the forecast"), a central outcome. Reader impact: a reader would not know the pilot under-delivered.
  - `under_emphasised`, minor: "Expansion to 300 households is planned" drops the grid-study condition.
  - `peripheral`, minor: "after two years of council debate". (This is also unsupported by the source; that is recorded under consistency, not here.)
- Counts: 1 major, 2 minor. The rule "One major problem" allows 2 to 3.
- Tree of thought: 3 (mix of relevant and less relevant; key information under-emphasised) against 2 (important points missing). Only one central point is missing, so 3.
- Score: **3**.

## What to submit for this metric

In `scores`, one entry, filled in this order:
- `criterion`: `relevance`
- `findings`: every finding, with label, severity, quotes and a one-sentence note
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
- `score`: 1–5, inside the range your findings allow
- `rationale`: why the chosen score won, in one or two sentences

Copy each problem a reader should act on into the run's `issues` too (kind:
omission, under-emphasis, peripheral or redundancy, or prompt_leak for revealed prompt text), with the same quotes.
