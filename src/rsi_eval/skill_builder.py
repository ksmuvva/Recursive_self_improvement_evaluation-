"""Write the skills in ``skills/`` from the rubric, so the two never drift apart.

Each metric skill (``skills/<metric>/SKILL.md``) is built from two files:

- ``rubric/sme_metrics.json``: the SME wording (criteria, anchors, steps) and the
  metric's ``scoring`` block (labels, severity, rules, boundaries, edge cases);
- ``rubric/skill_guidance.json``: the hand-written parts that are not rubric data
  (description, chain-of-thought steps, typical branches, worked example, issue kinds).

The leak-check skill (``skills/leak_check/SKILL.md``) is built from the rubric's
``leak_checks`` block and the ``leak_check`` entry of the guidance file.

Run ``uv run python scripts/build_skills.py`` after editing either file.
``tests/test_skills_sync.py`` fails when a committed skill differs from what this
module writes.
"""

from __future__ import annotations

import json
from pathlib import Path

from .rubric import Bound, Calibration, LeakChecks, Metric, Rubric, Scoring

GUIDANCE = Path("rubric/skill_guidance.json")

INTRO = """\
{title} is {short}. It is one of the four SME metrics that end users score
summaries on. The SME wording below is fixed and quoted exactly; the rest of this skill
says how to apply it so that the same summary gets the same score every time. The
machine-readable version is in `rubric/sme_metrics.json`."""

HOW_COMPUTED = """\
## How the score is computed

Evidence first, score last. You record findings, each with exact quotes; the findings
fix a range of allowed scores; then you weigh candidates inside that range and choose.
Every point below 5 must be paid for by a recorded problem finding: if you cannot quote
the problem, it does not lower the score. `submit_evaluation` checks all of this and
rejects a score outside the range its findings allow."""

QUOTE_NOTE = """\
"required" means the self-check rejects the finding without that quote. Quotes are
copied exactly from the text files; use "..." only to skip words inside one passage."""

COT_INTRO = """\
## How to score: chain of thought

Work through these steps in order and write each one down as a line of `reasoning`,
quoting the text instead of describing it."""

TREE = """\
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
   literally, and say in `rationale` why it beat the others."""

SUBMIT = """\
## What to submit for this metric

In `scores`, one entry, filled in this order:
- `criterion`: `{name}`
- `findings`: every finding, with label, severity, quotes and a one-sentence note
- `reasoning`: your chain-of-thought steps, in order
- `candidates`: every score you considered, each with `case_for` and `case_against`
- `score`: 1–5, inside the range your findings allow
- `rationale`: why the chosen score won, in one or two sentences

Copy each problem a reader should act on into the run's `issues` too (kind:
{kinds}), with the same quotes."""


def _bound(key: str, b: Bound) -> str:
    if key.startswith("label:"):
        what = f"`{key[6:]}`"
    elif ":" in key:
        severity, label = key.split(":", 1)
        what = f"{severity} `{label}`"
    else:
        what = key.replace("_", " ")
    if key in ("problem_share", "major_share"):
        parts = []
        if b.min is not None:
            parts.append(f"{what} at least {b.min:g}")
        if b.max is not None:
            parts.append(f"{what} at most {b.max:g}")
        return " and ".join(parts)
    if b.min is not None and b.max is None:
        return f"{b.min:g}+ {what}"
    if b.min is None and b.max is not None:
        return f"at most {b.max:g} {what}"
    return f"{b.min:g} to {b.max:g} {what}"


def _rules_table(scoring: Scoring) -> list[str]:
    lines = ["| Findings (first matching row) | Allowed score | Why |", "| --- | --- | --- |"]
    for rule in scoring.rules:
        when = " and ".join(_bound(k, b) for k, b in rule.when.items()) or "otherwise"
        lo, hi = rule.range
        allowed = str(lo) if lo == hi else f"{lo} to {hi}"
        lines.append(f"| {when} | {allowed} | {rule.why} |")
    return lines


def _bands(rubric: Rubric) -> str:
    parts = []
    for band, rng in rubric.scale.bands.items():
        lo, hi = rng[0], rng[-1]
        parts.append(f"{band} = {lo}" if lo == hi else f"{band} = {lo}–{hi}")
    return "Bands: " + ", ".join(parts) + "."


def calibration_section(metric: str, cal: Calibration) -> list[str]:
    """The calibration rules that apply to one metric, and its human-scored anchors."""
    out = ["### Calibration (checked by the self-check)", ""]
    if cal.about:
        out += [cal.about, ""]
    if cal.reader_impact is not None:
        ri = cal.reader_impact
        out.append(f"- **Reader impact.** Every {' or '.join(ri.severities)} problem finding ends its note with "
                   f"`{ri.marker}` and what it changes for the reader. {ri.rule}")
    if cal.review_notes is not None:
        rn = cal.review_notes
        out.append(f"- **Review notes.** A review note runs from its marker ({', '.join(f'`{m}`' for m in rn.markers)})"
                   f" to the end of its line. A problem finding that quotes only review-note text is at most "
                   f"{rn.max_severity}. {rn.rule}")
    for title, block, where in (("Notices", cal.notices, "summary quote"),
                                ("Source banners", cal.source_banners, "source quote")):
        if block is not None and metric in block.metrics:
            pats = ", ".join(f"`{p}`" for p in block.patterns)
            labels = f" ({', '.join(f'`{x}`' for x in block.labels)})" if block.labels else ""
            out.append(f"- **{title}.** A problem finding{labels} whose {where} matches one of {pats} is "
                       f"rejected. {block.rule}")
    if cal.self_refuting is not None and metric in cal.self_refuting.metrics:
        sr = cal.self_refuting
        pats = ", ".join(f"`{p}`" for p in sr.patterns)
        out.append(f"- **Self-refuting findings.** A {' or '.join(sr.severities)} finding whose note matches one of "
                   f"{pats} is rejected. {sr.rule}")
    out.append("")
    anchors = cal.anchors_for(metric)
    if anchors:
        out += ["#### Calibration anchors (human-scored)", "",
                ("Compare your findings and severities with these before deciding. A summary like the one "
                 "described, with findings like these, scores the same."), ""]
        for a in anchors:
            out.append(f"- **{a.case}** Score **{a.score}**.")
            out += [f"  - {x}" for x in a.findings]
            out.append(f"  - Why: {a.why}")
        out.append("")
    return out


def metric_skill(metric: Metric, rubric: Rubric, guide: dict) -> str:
    """The full SKILL.md text for one metric."""
    s = metric.scoring
    title = metric.name.capitalize()
    out = [
        "---", f"name: {metric.skill}", f"description: {guide['description']}", "---", "",
        f"# {title} (SME metric)", "",
        INTRO.format(title=title, short=metric.short), "",
        "## Definition (SME criteria)", "", metric.criteria, "",
        "## Score anchors (SME)", "",
    ]
    out += [f"- **{k} – {a.label}:** {a.description}" for k, a in metric.anchors.items()]
    out += ["", _bands(rubric), "", "## SME assessment steps", ""]
    out += [f"{i}. {step}" for i, step in enumerate(metric.steps, 1)]
    out.append("")
    if metric.notes:
        out += [metric.notes, ""]
    if s is not None:
        out += [f"**Use of the source:** {s.source_use}", "", HOW_COMPUTED, "",
                f"**Unit of evidence:** {s.unit}", "", "### Finding labels", "",
                "| Label | Kind | Meaning | Summary quote | Source quote | Usual severity |",
                "| --- | --- | --- | --- | --- | --- |"]
        for lb in s.labels:
            out.append(f"| `{lb.name}` | {lb.kind} | {lb.meaning} | {lb.summary_quote} | "
                       f"{lb.source_quote} | {lb.default_severity or 'none'} |")
        out += ["", QUOTE_NOTE, ""]
        if s.required_labels_any:
            names = ", ".join(f"`{n}`" for n in s.required_labels_any)
            out += [f"At least one finding must use one of: {names}.", ""]
        if s.every_sentence_needs_finding:
            out += [("Every sentence of the summary must be covered by at least one claim finding: "
                     "the self-check rejects a sentence no finding quotes."), ""]
        out += ["### Severity", ""]
        out += [f"- **{k}:** {v}" for k, v in s.severity.items()]
        for sev, examples in s.severity_examples.items():
            out += ["", f"Examples of **{sev}**:", ""] + [f"- {x}" for x in examples]
        out += ["", "### Scoring rules", ""] + _rules_table(s) + [""]
        if s.boundaries:
            out += ["### Between two adjacent scores", ""]
            out += [f"- **{k.replace('|', ' or ')}:** {v}" for k, v in s.boundaries.items()]
            out.append("")
        if s.do_not_penalise:
            out += ["### Do not penalise here", ""] + [f"- {x}" for x in s.do_not_penalise] + [""]
        if s.edge_cases:
            out += ["### Edge cases", ""] + [f"- {x}" for x in s.edge_cases] + [""]
        if rubric.calibration is not None:
            out += calibration_section(metric.name, rubric.calibration)
    steps = [step.replace("{key_points}", s.key_points if s else "") for step in guide["chain_of_thought"]]
    out += [COT_INTRO, ""] + [f"{i}. {step}" for i, step in enumerate(steps, 1)] + [""]
    out += [TREE, "", guide["typical_branches"], "", "## Worked example", ""]
    out += guide["worked_example"] + [""]
    out += [SUBMIT.format(name=metric.name, kinds=guide["issue_kinds"]), ""]
    return "\n".join(out)


def leak_skill(leaks: LeakChecks, rubric: Rubric, guide: dict) -> str:
    """The SKILL.md text for the leak-check skill."""
    out = ["---", f"name: {leaks.skill}", f"description: {guide['description']}", "---", "",
           "# Leak check: instruction leaks and prompt leaks", "", leaks.purpose, "",
           ("The machine-readable version is the `leak_checks` block of `rubric/sme_metrics.json`. "
            "This check adds no metric: each leak is a finding inside an existing SME metric, "
            "and the metric's own scoring rules turn it into an allowed score range."), "",
           "## The two kinds of leak", ""]
    for kind in leaks.kinds:
        metric = rubric.metric(kind.metric)
        lb = metric.scoring.label(kind.label) if metric and metric.scoring else None
        out += [f"### {kind.title}: `{kind.label}`, scored under {kind.metric}", "",
                kind.definition, ""]
        out += ["Typical forms:", ""] + [f"- {x}" for x in kind.examples] + [""]
        out += [f"**Not this kind:** {kind.not_this}", ""]
        out += ["**Severity:**", ""] + [f"- **{k}:** {v}" for k, v in kind.severity.items()] + [""]
        if lb is not None:
            out += [(f"Record it under `{kind.metric}` with the label `{lb.name}`: summary quote "
                     f"{lb.summary_quote}, source quote {lb.source_quote}, usual severity "
                     f"{lb.default_severity}. Issue kind: `{kind.issue_kind}`."), ""]
    out += ["## Judged against the source", "", leaks.source_rule, ""]
    out += ["## It is not a leak when", ""] + [f"- {x}" for x in leaks.not_a_leak] + [""]
    out += ["## Where leaks hide, by file type", ""]
    out += [f"- **{k}:** {v}" for k, v in leaks.format_hints.items()] + [""]
    out += ["## What code checks for you", "", leaks.code_scan, ""]
    out += [COT_INTRO.replace("## How to score: chain of thought", "## How to check: chain of thought"), ""]
    out += [f"{i}. {step}" for i, step in enumerate(guide["chain_of_thought"], 1)] + [""]
    out += ["## Before deciding: tree of thought", "", guide["tree_of_thought"], ""]
    out += ["## Worked example", ""] + guide["worked_example"] + [""]
    out += ["## What to submit", "", guide["submit"], ""]
    return "\n".join(out)


def build_skills(rubric: Rubric, guidance: dict) -> dict[str, str]:
    """skill folder name -> SKILL.md text, for every skill the rubric defines."""
    skills = {}
    for m in rubric.metrics:
        skills[m.skill] = metric_skill(m, rubric, guidance["metrics"][m.name])
    if rubric.leak_checks is not None:
        skills[rubric.leak_checks.skill] = leak_skill(rubric.leak_checks, rubric, guidance["leak_check"])
    return skills


def load_guidance(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_skills(rubric: Rubric, guidance: dict, skills_dir: Path) -> list[Path]:
    """Write every skill; return the files whose text changed."""
    changed = []
    for name, text in build_skills(rubric, guidance).items():
        path = skills_dir / name / "SKILL.md"
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        if old != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            changed.append(path)
    return changed
