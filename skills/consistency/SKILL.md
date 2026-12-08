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
| `review_note` | ok | Reviewer-facing text the summary marks as such: a judgment or prompt inside a 'Potential Review' note ('The accounts differ as to ...', 'This may warrant review', 'The transcript does not resolve this ambiguity') or a reader-facing notice ('Some information may be missing or incorrect', 'You must review all evidence before making a decision'). It tells the reader what to check, not what the source says. A specific fact a review note reports ('The transcript records the feared individual as “Adamu”') is still a claim. | required | none | none |
| `not_a_claim` | ok | Leaked template instructions or prompt text that say nothing about the source, so there is no fact to check. The leak itself is scored under fluency (`instruction_leak`) or relevance (`prompt_leak`); facts next to it are still claims. | required | none | none |

"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage.

At least one finding must use one of: `supported`, `implied_flagged`, `implied_unflagged`, `unsupported`, `contradicted`, `imprecise`.

Every sentence of the summary must be covered by at least one claim finding: the self-check rejects a sentence no finding quotes.

### Severity

- **minor:** An imprecision that does not materially alter the meaning of the fact (the 4 anchor): a reader relying on the summary would believe the same thing about the claim, the harm, the dates and the people involved. Includes a slip in the order of two events, a word the source does not use that does not change the fact, and a fair reading of a garbled answer. An unsupported or unflagged implied claim is minor only if it adds no fact a reader would rely on (e.g. a harmless connective).
- **major:** A fact a reader relies on is wrong, invented, or stated with more certainty than the source gives: wrong number, name, date, direction, cause, attribution or condition (the 3/2 anchors). The SME steps say to penalise these strongly, so major is the default for unsupported, contradicted and implied_unflagged. Before keeping it major, write what it changes for the reader after 'Reader impact:'; if the answer is 'nothing a reader would act on', it is minor. Ask what the reader would get wrong about the claim, the harm, the dates or the people: a broader word that still describes what the source records, or one item of a list carried over to a second person whose own account is not what the decision rests on, changes none of these.
- **critical:** The central fact of the source is misrepresented so the overall account is wrong, or errors run through the whole summary (the 1 anchor).

Examples of **minor**:

- 'The Applicant then left Niger, later staying in Agadaz for three days before departure' when Agadaz was the last stop inside Niger before he left: the order of two travel stops slips, but the route, the stay and the claim are unchanged (imprecise, minor).
- 'there was no effective police or soldiers in the village' for 'There is no police or no soliders in the village': 'effective' is the summary's word, but the fact a reader takes away is the same (imprecise, minor).
- 'about a month after the father's death the group came to the Applicant's home' when he left about a month after the death and the visit happened within that month (imprecise, minor).
- 'Adamu ... kills people who do not follow him' as a reading of a garbled answer ('a person that follow or listen to him or follow him, he just kills the person'): a fair interpretation, not an invented fact (imprecise, minor).
- 'They were taken to the police station, detained for 3 days, interviewed separately 3 times, threatened, and she was beaten' when the applicant and her mother were detained together but only the applicant said 'they threatened me': the plural carries one item of the list to the mother; what happened to the applicant, the place, the length and the harm are right (imprecise, minor).
- 'She also described fear arising from religious activities' when she described being arrested and beaten at a home prayer meeting but answered 'No' to other reasons for claiming asylum: she did describe the religious events; the summary's framing goes a step past her words without saying she claims on that ground (imprecise, minor).

Examples of **major**:

- 'The father was killed on 10 October 2023' when the source says 10 September 2023: a reader would rely on the wrong date.
- 'The Applicant was arrested by the police' when the source says he was never arrested: invents an event the claim turns on.
- 'The council will build the plant' for 'plans to build, subject to funding': drops the condition a reader needs.
- Saying the Applicant reported the threat when the source says his mother did: wrong attribution of a fact a decision rests on.
- 'She is claiming asylum on religious grounds as well' when she said her only reason was her political membership: tells the reader she advances a ground she denied.

Examples of **critical**:

- A summary of a claim based on political activity that says throughout that the applicant claims on religious grounds, names the wrong persecutor, and places the detention in the wrong year: the account a reader takes away is not the one in the source (critical, so 1).

### Scoring rules

| Findings (first matching row) | Allowed score | Why |
| --- | --- | --- |
| 1+ critical | 1 | A critical finding matches the Very poor (1) anchor. |
| problem share at least 0.5 and 1+ major | 1 to 2 | Half or more of the claims are problems, including a major one: 'largely factually inconsistent' (1) or 'multiple factual errors' (2). |
| 3+ major | 2 | Three or more major errors match 'multiple factual errors or misrepresentations that reduce confidence in its accuracy' (2). |
| 2+ major and major share at least 0.1 | 2 | Two major errors that are a tenth or more of the claims checked: errors that frequent 'reduce confidence in its accuracy' (2). Major share = major and critical findings divided by all findings except minor problems. |
| 2+ major and 1+ major `contradicted` | 2 to 3 | Two major errors, one of them a reversal (the source says otherwise): 2 if the reversal concerns the source's central fact (penalise strongly), else 3. |
| 1+ major and major share at least 0.1 | 2 to 3 | One major error in a short summary (a tenth or more of its claims): 3, or 2 if it concerns the source's central fact. |
| 1+ major and 1+ major `contradicted` | 2 to 3 | One reversal among many supported claims: 'some factual inconsistencies ... broadly accurate' (3), or 2 if it reverses the source's central fact. |
| 1+ major | 3 | One or two major errors that are not reversals, among many supported claims (under a tenth): 'some factual inconsistencies or errors ... though the overall account remains broadly accurate' (3). Not 2: two slips in a long, otherwise accurate summary are not 'multiple factual errors that reduce confidence' in it. |
| 3+ minor and problem share at least 0.2 | 3 to 4 | Several imprecisions that make up a fifth or more of the claims: 4 if none changes meaning even together, 3 if together they blur the account. Fewer, among many supported claims, stay at 4. |
| 1+ minor | 4 | 'Minor inaccuracies or imprecisions ... do not materially alter the meaning' (4). |
| otherwise | 5 | Every claim supported or correctly flagged as implied: 'All facts ... fully consistent' (5). |

### Between two adjacent scores

- **4 or 5:** 5 needs every claim supported or flagged as implied. One imprecision is a minor finding, so 4.
- **3 or 4:** Does any error change what a reader would believe about a fact? If yes, it is major and 4 is out.
- **2 or 3:** 2 needs 'multiple factual errors ... that reduce confidence': three or more major errors, two that are a tenth or more of the claims, or a reversal of the source's central fact. One or two major errors among many supported claims, with the overall account broadly accurate, are 3.
- **1 or 2:** 1 when the account as a whole is wrong (central fact misrepresented, or most claims are problems).

### Do not penalise here

- Omissions and selection: relevance.
- Language and structure: fluency and coherence.
- Correct paraphrase, rounding ('about 8 percent' for 8.1 percent), unit conversion or arithmetic derived from source figures.

### Edge cases

- A true fact from outside the source is still unsupported: consistency is judged against the source only.
- Certainty matters: 'will' for 'plans to', 'caused' for 'may have contributed', or dropping a condition, is implied_unflagged (major).
- Evaluative words the source does not use ('successful', 'disappointing') are unsupported claims; minor if mild, major if they change the judgment a reader takes away.
- Attribution: saying A said something that B said is contradicted (major) when the fact moves to the person whose account a decision rests on, or the reader would believe the wrong person made a claim or suffered a harm the claim turns on. When the fact itself is reported correctly and only who voiced or shared it slips (the interviewer's question reported as the applicant's statement; 'they were threatened' for two detainees when only the applicant reported threats, in a sentence about both being detained together), it is imprecise, minor.
- One sentence often holds several claims; split it and classify each.
- When the source is internally inconsistent, a summary that follows either version is supported; note it.
- Metadata fields (ids, names, dates, file names, such as 'Interview id: ...' or 'Source pdf: ...') are record-keeping, not claims about what the source says. Check one only when the source holds the same field, and record a finding only if it is contradicted there; a field the source does not hold is neither supported nor unsupported.
- A citation such as '[AIR Question 36-40]' says where in the source a claim comes from: check the claim against the cited part first. It belongs to the sentence it follows.
- Leaked text: cover leaked template instructions or prompt text with `not_a_claim`, so one leak does not lower consistency as well. Use it only for the leaked words: the self-check rejects a `not_a_claim` that no `instruction_leak` (fluency) or `prompt_leak` (relevance) finding quotes. Facts next to the leak are still claims: a document listed as 'Passport' with 'Unknown' still says a passport is listed, so check it against the source.
- When the source calls the same person, group or place by different names (interpretation, transcription or anonymisation), a summary that uses one of those names is supported, not implied_unflagged; more so when the summary flags the naming in a review note. At most imprecise, minor.
- Review notes: the judgments and prompts in a 'Potential Review' note ('The accounts differ as to ...', 'This may warrant review') are `review_note`, not claims. Facts the note reports are claims, but a finding on text inside a review note is at most minor: the note asks the reader to check, it does not tell them a fact to rely on. The self-check rejects a major or critical finding that quotes only review-note text.
- Reader-facing notices such as 'Some information may be missing or incorrect' or 'You must review all evidence before making a decision' are `review_note`: they describe the summary, not the source. The self-check rejects a problem finding on them.
- A finding whose own note says the source is explicit, or that only the wording is awkward, is not a factual error: label the claim supported (or imprecise, minor) and leave the wording to fluency. The self-check rejects a major or critical finding whose note says so.
- Framing words: a summary that says the person 'described', 'raised' or 'referred to' something the source records them describing is supported, or at most imprecise, minor, even if the person did not put it forward as a separate ground. It is implied_unflagged, major, only when the summary states the person claims or fears something they denied (e.g. 'she claims asylum on religious grounds' when she said her only reason was political).
- Count before you score: say how many claims you checked and how many are problems. A score of 2 needs the errors to be multiple and to undermine confidence in the summary as a whole, not one or two slips among dozens of supported claims.
- Documents listed under a documentation heading: when the person does not hold a listed document (never issued, used and gone, still to be sent), the entry should say so. If its own text says so, it is supported; if only the heading implies the document is held, imprecise, minor: the list can mislead, but no fact about the claim changes.

### Calibration (checked by the self-check)

How severity is kept in line with human scoring. These checks never change what a metric means: they stop a slip being scored as a serious error, and stop text that is not content (review notes, notices, file banners) from lowering a score. The anchors are human-scored cases to compare against. The self-check (src/rsi_eval/self_check.py, calibration_problems) enforces every rule here except the anchors.

- **Reader impact.** Every major or critical problem finding ends its note with `Reader impact:` and what it changes for the reader. Say what a reader relying on the summary would now believe or decide differently. If nothing a reader relies on changes, lower the finding to minor.
- **Review notes.** A review note runs from its marker (`Potential Review\s*:`) to the end of its line. A problem finding that quotes only review-note text is at most minor. Review notes ask the reader to check something; they are not facts a reader relies on. Lower the finding to minor, or, in consistency, label the note's judgment `review_note`.
- **Notices.** A problem finding whose summary quote matches one of `some information may be (missing|incorrect)`, `you must review all (the )?evidence`, `(generated|produced|written) (by|with|using) (an? )?(AI|artificial intelligence|language model)`, `\bAI[- ]generated\b`, `does not constitute an? (asylum )?decision` is rejected. A reader-facing notice describes the summary, not the source. In consistency label it `review_note`; in relevance record nothing for it.
- **Source banners.** A problem finding (`missing`, `under_emphasised`, `contradicted`, `imprecise`, `implied_unflagged`, `unsupported`) whose source quote matches one of `synthetic test data`, `not a live case record`, `^\s*(draft|sample|specimen|confidential|watermark)\s*$` is rejected. File status banners and watermarks describe the file, not its content: they are never key points and never facts to check. Drop the finding.
- **Self-refuting findings.** A major or critical finding whose note matches one of `\b(is|are|was|were) explicit\b`, `\bsource is explicit\b`, `\bonly the (wording|phrasing)\b`, `\b(wording|phrasing) is (awkward|unclear|clumsy|loose)\b`, `\bawkward(ly)?\b`, `\b(faithful|accurate) (quotation|quote|paraphrase)\b`, `\bnot (a|an) (factual )?(error|contradiction)\b` is rejected. If the source states the fact, the claim is supported (or imprecise, minor). Wording belongs to fluency.

#### Calibration anchors (human-scored)

Compare your findings and severities with these before deciding. A summary like the one described, with findings like these, scores the same.

- **Run1 of Source-1212-0099-0496-5982 (synthetic asylum interview, 125 questions; template summary with a 'Potential Review' note per section). Scored by hand with this rubric; human reviewers also passed it.** Score **4**.
  - imprecise, minor: 'about a month after the father's death the group came to the Applicant's home' (he left about a month after; the visit was within that month).
  - imprecise, minor: 'The Applicant then left Niger, later staying in Agadaz for three days before departure' (Agadaz was the last stop inside Niger).
  - imprecise, minor: 'no effective police or soldiers' ('effective' is the summary's word); 'kills people who do not follow him' is a fair reading of a garbled answer.
  - Why: About 33 claims checked; nearly all supported. The Potential Review notes flag where the transcript conflicts with itself (Adamu, Kevin Griffin and Nathan Silva; Zandar and Tracy Tyler), and following either version of a self-contradicting source is supported. No error changes the claim, the harm or the protection picture.
- **LLM_API_Output Run1 of Source-1212-0099-0612-7804 (synthetic Vietnamese asylum interview; political claim, Brotherhood of Democracy; about 48 claims). Human reviewers scored 4/5/4/5 (coherence, fluency, relevance, consistency); the manual scoring with this rubric gave 4/4/4/4; the agent gave 4/4/3/2 before this calibration.** Score **4**.
  - imprecise, minor: 'detained for 3 days, interviewed separately 3 times, threatened' extends 'threatened' to the mother; only the applicant reported threats.
  - imprecise, minor: 'She also described fear arising from religious activities' though she answered 'No' to other reasons for asylum; she did describe the religious arrest.
  - imprecise, minor: the interviewer's points about the membership card and joining date reported as hers.
  - Why: About 48 claims checked; all but two or three supported. No error changes the claim (political membership), the harm (3 days' detention, beating, signed commitment) or who suffered it, so 4. Even if a reviewer kept one of them major, one error among 48 supported claims is 3 by the rules, never 2. Humans gave 5; the rubric's 5 needs no imprecision at all, so the recorded slips hold it at 4.

## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Source facts.** Read the source and note its facts, marking which are explicitly stated and which are only implied (SME step 1).
2. **Split the summary into claims.** One fact per claim: numbers, names, dates, causes, outcomes, attributions, and how certain it is. A sentence often holds several claims.
3. **Classify every claim** against the source, with the summary quote and the source passage: `supported`, `implied_flagged`, `implied_unflagged`, `unsupported`, `contradicted` or `imprecise`. Every sentence of the summary must be covered by at least one claim. Leaked template instructions or prompt text (see the leak scan) are `not_a_claim`; facts next to them are still claims.
4. **Check the risky details twice:** numbers and units, names, dates, who said or did what, cause and effect, and certainty words (will, plans to, may, caused, contributed).
5. **Penalise strongly** (SME steps 2 to 4): `unsupported`, `contradicted` and `implied_unflagged` are major unless the claim adds no fact a reader would rely on.
6. **Severity.** Ask of each problem: does it change what a reader would believe about the fact? Yes is major, and its note ends with 'Reader impact:' and what changes; no is minor (`imprecise`). If your own note says the source is explicit or only the wording is off, it is not a factual error. Judgments inside 'Potential Review' notes and reader-facing notices are `review_note`; facts a review note reports are at most minor problems. The central fact wrong, or errors throughout, is one critical finding.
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
  - `contradicted`, major: "beat its forecast" (source: "about 8 percent below the forecast of 565 MWh"). Reader impact: a reader would believe the pilot beat its target.
  - `implied_unflagged`, major: "The council will expand to 300 households next year" (source: "plans to expand ... subject to a grid capacity study"). The plan and the condition became a certainty. Reader impact: a reader would treat the expansion as decided.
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
