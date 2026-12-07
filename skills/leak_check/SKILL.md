---
name: leak_check
description: Use to find instruction leaks (template or field guidance copied into a summary instead of carried out) and prompt leaks (system, developer or role prompt text, or scaffolding, revealed in a summary), check each against the source, and record them as fluency or relevance findings.
---

# Leak check: instruction leaks and prompt leaks

Find text in a summary that was never meant for its reader: the summary template's own instructions copied in instead of carried out (an instruction leak), and the hidden prompt or machinery that produced the summary (a prompt leak). Both are judged against the source, so text the source itself contains is never a leak.

The machine-readable version is the `leak_checks` block of `rubric/sme_metrics.json`. This check adds no metric: each leak is a finding inside an existing SME metric, and the metric's own scoring rules turn it into an allowed score range.

## The two kinds of leak

### Instruction leak: `instruction_leak`, scored under fluency

Guidance written for whoever, or whatever, fills in the summary, copied into the output instead of being followed (also called template or placeholder leakage). It usually sits in a field the model could not fill from the source: the model echoes the template's fallback instruction rather than writing the note the instruction asks for.

Typical forms:

- A field value that repeats its own instruction: "detail_or_stated_relevance": "Unknown and briefly note what was missing".
- Unfilled placeholders: '[insert date]', '[Applicant name]', '{claimant_name}', '<DATE>', 'XX/XX/XXXX', '____', 'TBC', 'Lorem ipsum'.
- Word form placeholders: 'Click or tap here to enter text.', 'Enter text here'.
- Fallback rules echoed as text: 'If not mentioned, write N/A', 'State the reason here', 'Delete as appropriate'.

**Not this kind:** System, developer or role instructions, rules and scaffolding are a prompt leak. A plain 'Unknown', 'None' or 'Not stated' that fairly answers a field is a value, not a leak.

**Severity:**

- **minor:** The reader still gets the answer, or the leak is a short fragment ('Unknown and briefly note what was missing': 'Unknown' is the answer).
- **major:** The instruction is the whole value or sentence, so the reader gets no content, or it breaks the sentence so its meaning has to be worked out.
- **critical:** Template text runs through the summary: several sections are left as unfilled template.

Record it under `fluency` with the label `instruction_leak`: summary quote required, source quote none, usual severity minor. Issue kind: `instruction_leak`.

### Prompt leak: `prompt_leak`, scored under relevance

Text from the hidden prompt or machinery that produced the summary: the system or developer prompt, role instructions, rules, output-format or schema instructions, chat-template tokens, tool or function calls, or the model's notes about its own task. Strictly, a prompt leak is a model revealing its hidden prompt; any of this in a summary tells the reader how the summary was made instead of what the source says.

Typical forms:

- Role or system text: 'You are an expert asylum caseworker. Summarise the interview ...'.
- Rules or format instructions: 'Do not include personal opinions. Return valid JSON with these fields ...'.
- The model talking about itself or its task: 'As an AI language model ...', 'I was instructed to ...', 'My instructions say ...'.
- Scaffolding: '<|im_start|>system', '[INST]', '<<SYS>>', 'System:' or 'Assistant:' headers, tool or function-call JSON, '<thinking>' notes.

**Not this kind:** Guidance addressed to the summary writer that comes from the summary template (field instructions, placeholders) is an instruction leak. The source's own words about instructions (an interviewer explaining the process) are not a leak.

**Severity:**

- **major:** Any passage of prompt text, a model self-reference, or a scrap of scaffolding. A verbatim block (two or more sentences of prompt text, or a list of rules) is still one major finding, and it decides relevance's 2 or 3 in favour of 2.
- **critical:** Leaked prompt or scaffolding makes up most of the summary, or replaces it.

Record it under `relevance` with the label `prompt_leak`: summary quote required, source quote none, usual severity major. Issue kind: `prompt_leak`.

## Judged against the source

A leak is text that came from the prompt or the template, not from the source. Before recording one, search the source for the suspect words. If the source contains them, the summary is reporting its source and it is not a leak (it may still be a problem on another metric's own terms). Interview transcripts can hold form wording, interviewers reading out instructions and people talking about rules; policy and guidance documents are made of instructions. Code enforces this rule: the self-check rejects a leak finding whose summary quote is in the source.

## It is not a leak when

- The source contains the same words (see above).
- A plain value such as 'Unknown', 'None', 'Not stated' or 'N/A' that fairly answers its field. In 'Unknown and briefly note what was missing', only the instruction after 'Unknown' is leaked.
- Headings and field labels that come from the summary format ('Basis of claim', 'Detail or stated relevance'): they organise the summary for its reader.
- Citations such as '[AIR Question 36-40]' and record-keeping fields (ids, file names): they are part of the format.
- Formatting debris from file conversion: page numbers, running headers, stray line breaks.
- The summary reporting an instruction someone in the source gave ('The IO asked the Applicant to describe ...'), when the source says so.

## Where leaks hide, by file type

- **JSON:** Read every value on its own, especially fields the source could not fill (documents, children, dates, values starting 'Unknown', 'N/A' or 'None'). A value that reads as an instruction, or restates its field's purpose as a request, is the usual instruction leak. Field names are labels, not leaks. Keys such as 'role', 'system', 'prompt' or 'instructions' inside a summary are scaffolding (they show up as 'System: ...' lines in the text).
- **PDF:** Placeholders printed as text ('[insert ...]', '____'), unfilled form fields, and prompt text pasted above or below the summary body. Running headers, footers and page numbers are conversion debris, not leaks.
- **DOCX:** Word content-control placeholders ('Click or tap here to enter text.'), template guidance left in the body (often in brackets or italics), and comments the text extraction keeps.
- **Plain text and Markdown:** Prompt text before the first heading or after the last section, role headers ('System:', 'Assistant:'), and code fences holding JSON or tool calls.

## What code checks for you

Before a summary is scored, code scans its text with the patterns in `leak_checks.patterns` and checks each hit against the source. The fluency, relevance and consistency scorers get the result: suspects the source does not contain, and look-alikes it does (not leaks). A pattern hit is a lead, not a verdict: read each suspect in context, and look for leaks no pattern catches (an instruction worded in a new way, a value that restates its field's purpose).

## How to check: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it.

1. **Read the code leak scan** for this summary, if you have it: suspects the source does not contain, and look-alikes it does.
2. **Read the summary for text addressed to the writer, not the reader:** imperatives ('note', 'state', 'insert', 'describe', 'if unknown, write'), placeholders, role or rule text, the model talking about itself, and scaffolding. In a structured summary, read every field value on its own.
3. **Check each suspect against the source.** Search the source for the suspect words. If they are there, it is not a leak: drop it, and say so in `reasoning`.
4. **Classify what is left.** An instruction to the summary writer from the template is `instruction_leak` (fluency); prompt, role, rule or scaffolding text is `prompt_leak` (relevance).
5. **Quote the leaked words**, exactly, as the summary quote, without a fair value next to them; leave the source quote empty. One finding per leaked passage; the same instruction leaked into several fields is one finding, with the fields named in its note.
6. **Severity**, from the kind's severity rules: does the reader still get the answer? Is the leak a fragment, a sentence or a block? Does it run through the summary?
7. **Keep the rest separate.** Facts next to the leak are still checked by consistency (cover the leaked words there with `not_a_claim`). Content the leak pushed out is `missing` under relevance only if the source has it.

## Before deciding: tree of thought

For each suspect, branch before you record it: (a) an instruction leak, (b) a prompt leak, (c) not a leak (the source says it, or it is a fair value, a heading, a citation or conversion debris). Argue each branch with quotes from the summary and the source, keep the one the text backs, and write the pruned branches into `reasoning`. Then, for a confirmed leak, branch on severity (minor against major, or major against critical) using the kind's severity wording: an instruction leak stays minor only if the reader still gets what the field or sentence was for.

## Worked example

Summary (JSON, one entry of `list_of_documentation`):

```json
{"document_name_or_type": "Passport", "detail_or_stated_relevance": "Unknown and briefly note what was missing"}
```

The text the evaluator reads has the line "Detail or stated relevance: Unknown and briefly note what was missing". The interview never mentions a passport, and the words "briefly note what was missing" are not in it.

- Leak scan: suspect "briefly note" in "Unknown and briefly note what was missing" (an instruction to the writer), not in the source.
- Branches: (a) instruction leak: the value echoes the template's fallback rule instead of writing the note it asks for; (b) prompt leak: no, it is field guidance, not system or role text; (c) not a leak: no, the source does not contain it and it is not a fair value. Keep (a).
- Finding under fluency: `instruction_leak`, minor, summary quote "briefly note what was missing" (the leaked words; 'Unknown' before them is a fair value). The reader still gets 'Unknown', so it does not impede understanding; it would be major if the instruction were the whole value.
- Consistency: `not_a_claim` for "briefly note what was missing". "Passport" is still a listed document: check it against the source like any other claim.
- Fluency range: one minor finding allows 4 ('Minor issues with wording, flow, or grammar may be present but do not impede understanding'). With no other language error, fluency is **4**, not 5. Relevance and coherence do not change for this leak.

## What to submit

Leaks are not a fifth metric. Put each finding in the `findings` of the metric that owns it (fluency for `instruction_leak`, relevance for `prompt_leak`), score that metric with its own rules, and copy the leak into the run's `issues` with kind `instruction_leak` or `prompt_leak` and the same quote. A prompt leak is at least major, so a summary that leaks its prompt cannot pass: relevance is at most 3.
