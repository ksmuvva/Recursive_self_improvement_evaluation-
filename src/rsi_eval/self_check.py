"""The agent's self-check gate.

The agent finishes by calling ``submit_evaluation``. The tool checks the report
against the actual files (do the quotes really appear? is every summary
accounted for? are runs compared?). If it finds problems, the problems go back
to the agent, which revises and resubmits. The run only ends when a submission
passes, or when the round limit is hit, in which case the remaining problems are
kept in the saved report. Nothing here decides *how* to evaluate; that stays
with the agent.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents import (
    FunctionToolResult,
    RunContextWrapper,
    ToolsToFinalOutputResult,
    function_tool,
)

from .cases import is_metadata_field, split_sentences
from .citations import has_citations
from .inventory import Inventory
from .report import NOT_SCORED, CriterionScore, EvaluationReport, unreliable_runs  # noqa: F401
from .rubric import SEVERITIES, Calibration, LeakChecks, Metric, Rubric

SUBMIT_TOOL_NAME = "submit_evaluation"


@dataclass
class EvalContext:
    """Per-run state shared with the agent's core tool."""

    inventory: Inventory
    rubric: Rubric | None = None
    max_rounds: int = 5
    refine: bool = False
    workspace_root: Path | None = None  # set once the sandbox exists
    attempts: int = 0
    history: list[list[str]] = field(default_factory=list)  # problems found per attempt
    accepted: EvaluationReport | None = None
    unresolved: list[str] = field(default_factory=list)
    skills_dir: Path | None = None  # metric skills, read by tools that score
    scorer_model: Any = None  # model for tools that call a model to score (None = SDK default)
    lessons: list[str] = field(default_factory=list)  # lessons from earlier trusted runs, for the scorers
    # Citation precision (tool two): the format config, the judging model, and the results
    citation_config: Any = None
    citation_judge: Any = None
    citations_required: bool = False  # the citation_precision tool is loaded
    citation_results: dict[tuple[str, str], Any] = field(default_factory=dict)
    # Citation consistency (tool three): the judging model and the results per source
    consistency_judge: Any = None
    consistency_required: bool = False  # the citation_consistency tool is loaded
    consistency_results: dict[str, Any] = field(default_factory=dict)
    # Semantic judgment (tool four): the settings, the embedding model, the chat model that
    # gives the verdicts (None = verdicts from the embeddings alone), and the results per source
    semantic_config: Any = None
    semantic_embedder: Any = None
    semantic_judge: Any = None
    semantic_required: bool = False  # the semantic_judgment tool is loaded
    semantic_results: dict[str, Any] = field(default_factory=dict)
    semantic_skipped: str | None = None  # why semantic judgment did not run (no embedding model set)
    # Source faithfulness (tool five): the NLI judge and the reports per source (one per summary)
    faithfulness_judge: Any = None
    faithfulness_required: bool = False  # the source_faithfulness tool is loaded and can run
    faithfulness_results: dict[str, list[Any]] = field(default_factory=dict)
    faithfulness_skipped: str | None = None  # why source faithfulness did not run (no embedding model set)
    # The user's choice of tools for this run (tool_choice.py): the ones chosen, the ones left out,
    # and whether the summaries are scored at all (False = summary scoring was left out).
    chosen: tuple[str, ...] = ()
    not_chosen: tuple[str, ...] = ()
    scoring_required: bool = True
    # Live commentary on the terminal (None or disabled = quiet)
    commentary: Any = None

    def say(self, text: str) -> None:
        """A line of commentary from inside a tool."""
        if self.commentary is not None:
            self.commentary.detail(text)
    # Sources the input guard stopped before scoring: source -> (reason, its summaries)
    not_evaluated: dict[str, tuple[str, list[str]]] = field(default_factory=dict)

    @property
    def trusted(self) -> bool:
        """True when every input was readable and the last submission passed every check."""
        return not self.not_evaluated and not self.unresolved


_TRANSLATE = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                            "–": "-", "—": "-", " ": " "})


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE).lower()
    return re.sub(r"\s+", " ", text).strip()


def _quote_found(quote: str, text: str | None) -> bool:
    if text is None:
        return False
    q = _normalise(quote).strip(" .\"'")
    if not q:
        return True
    if q in _normalise(text):
        return True
    # Allow an elided quote ("first part ... last part") if every part is present in order.
    parts = [p.strip(" .\"'") for p in re.split(r"\.\.\.|…", q) if p.strip(" .\"'")]
    if len(parts) > 1:
        haystack, pos = _normalise(text), 0
        for part in parts:
            pos = haystack.find(part, pos)
            if pos < 0:
                return False
            pos += len(part)
        return True
    return False


def validate(report: EvaluationReport, ctx: EvalContext) -> list[str]:
    """Return a list of concrete problems with the report; empty means it passes."""
    inv = ctx.inventory
    problems: list[str] = []
    source_names = {s.rel for s in inv.sources}
    summary_names = {s.rel for s in inv.summaries}
    refined_texts = _refined_texts(report, ctx, problems)

    seen_sources: set[str] = set()
    seen_summaries: set[str] = set()

    for ev in report.evaluations:
        if ev.source_file not in source_names:
            problems.append(f"Unknown source_file '{ev.source_file}'. Use names from inventory.json.")
            continue
        seen_sources.add(ev.source_file)
        source_text = inv.source_text(ev.source_file)
        run_files = []
        for run in ev.runs:
            where = f"{ev.source_file} / {run.summary_file}"
            if run.summary_file in refined_texts:
                summary_text = refined_texts[run.summary_file]
            elif run.summary_file in summary_names:
                summary_text = inv.summary_text(run.summary_file)
                seen_summaries.add(run.summary_file)
            else:
                problems.append(f"{where}: unknown summary_file. Use names from inventory.json.")
                continue
            run_files.append(run.summary_file)
            if not ctx.scoring_required:  # the user left summary scoring out: the run is listed, not judged
                if run.scores or run.issues or run.verdict != NOT_SCORED:
                    problems.append(f"{where}: summary scoring is switched off for this run. Give this run "
                                    f"`scores: []`, `verdict: \"{NOT_SCORED}\"` and `issues: []`.")
                continue
            if run.verdict == NOT_SCORED:
                problems.append(f"{where}: \"{NOT_SCORED}\" is only for a run with summary scoring switched "
                                "off. Score the summary and give it a verdict.")
            if not run.scores:
                problems.append(f"{where}: no criterion scores.")
            for s in run.scores:
                if not 1 <= s.score <= 5:
                    problems.append(f"{where}: score for '{s.criterion}' is {s.score}; use 1 to 5.")
                problems.extend(_reasoning_problems(where, s))
                metric = ctx.rubric.metric(s.criterion) if ctx.rubric is not None else None
                leaks = ctx.rubric.leak_checks if ctx.rubric is not None else None
                cal = ctx.rubric.calibration if ctx.rubric is not None else None
                problems.extend(_finding_problems(where, s, metric, summary_text, source_text, leaks, cal))
            if ctx.rubric is not None:
                problems.extend(_rubric_problems(where, run.scores, run.verdict, ctx.rubric))
                problems.extend(_no_claim_problems(where, run.scores, ctx.rubric.leak_checks))
            for i, issue in enumerate(run.issues, 1):
                if issue.summary_quote and not _quote_found(issue.summary_quote, summary_text):
                    problems.append(
                        f"{where}: issue {i} summary_quote is not in the summary text: "
                        f"\"{issue.summary_quote[:120]}\". Copy it exactly."
                    )
                if issue.source_quote and not _quote_found(issue.source_quote, source_text):
                    problems.append(
                        f"{where}: issue {i} source_quote is not in the source text: "
                        f"\"{issue.source_quote[:120]}\". Copy it exactly."
                    )
                if not issue.summary_quote and not issue.source_quote:
                    problems.append(f"{where}: issue {i} has no evidence quote at all.")

        if not ctx.scoring_required:
            if ev.comparisons or ev.trend:
                problems.append(f"{ev.source_file}: summary scoring is switched off for this run. Give this "
                                "source `comparisons: []` and `trend: null`.")
        elif len(run_files) >= 2:
            if not ev.comparisons:
                problems.append(
                    f"{ev.source_file}: has {len(run_files)} runs but no run comparisons."
                )
            covered = set()
            for c in ev.comparisons:
                for name in (c.run_a, c.run_b):
                    if name not in run_files:
                        problems.append(
                            f"{ev.source_file}: comparison names '{name}', which is not one of its runs."
                        )
                covered.update({c.run_a, c.run_b})
            missing = set(run_files) - covered
            if ev.comparisons and missing:
                problems.append(
                    f"{ev.source_file}: runs never compared: {', '.join(sorted(missing))}."
                )
            if not ev.trend:
                problems.append(f"{ev.source_file}: has several runs but no trend.")

    if ctx.citations_required:
        for ev in report.evaluations:
            for run in ev.runs:
                key = (ev.source_file, run.summary_file)
                text = refined_texts.get(run.summary_file) or inv.summary_text(run.summary_file)
                if key not in ctx.citation_results and has_citations(text, ctx.citation_config):
                    problems.append(f"{ev.source_file} / {run.summary_file}: it has citations but they were "
                                    "not checked. Run citation_precision on it.")

    if ctx.consistency_required:
        for ev in report.evaluations:
            texts = [inv.summary_text(r.summary_file) for r in ev.runs]
            readable = [t for t in texts if t]
            cited = any(has_citations(t, ctx.citation_config) for t in readable)
            if len(readable) >= 2 and cited and ev.source_file not in ctx.consistency_results:
                problems.append(f"{ev.source_file}: it has {len(readable)} runs but their citations were not "
                                "compared. Run citation_consistency on it.")

    if ctx.semantic_required:
        for ev in report.evaluations:
            readable = [t for t in (inv.summary_text(r.summary_file) for r in ev.runs) if t]
            if len(readable) >= 2 and ev.source_file not in ctx.semantic_results:
                problems.append(f"{ev.source_file}: it has {len(readable)} runs but their meaning was not "
                                "compared. Run semantic_judgment on it.")

    if ctx.faithfulness_required:
        for ev in report.evaluations:
            # The same summaries the tool checks: the ones paired with this source that could be read.
            # A source with one summary counts too: there is no run to compare, but it can still be wrong.
            readable = [n for n in inv.suggested_pairs.get(ev.source_file) or [] if inv.summary_text(n)]
            if readable and inv.source_text(ev.source_file) and ev.source_file not in ctx.faithfulness_results:
                problems.append(f"{ev.source_file}: its {len(readable)} summary file(s) were not checked "
                                "against the source. Run source_faithfulness on it.")

    for name in sorted(source_names - seen_sources - set(report.unmatched_sources)):
        problems.append(f"Source '{name}' is neither evaluated nor listed in unmatched_sources.")
    for name in sorted(summary_names - seen_summaries - set(report.unmatched_summaries)):
        problems.append(f"Summary '{name}' is neither evaluated nor listed in unmatched_summaries.")

    if not report.self_critique.strip():
        problems.append("self_critique is empty: say what you checked and corrected.")
    return problems


MIN_REASONING_STEPS = 2
MIN_CANDIDATES = 2


def _reasoning_problems(where: str, s: CriterionScore) -> list[str]:
    """Check the chain of thought and the tree of thought behind one score."""
    problems = []
    label = f"{where}: '{s.criterion}'"
    steps = [step for step in s.reasoning if step.strip()]
    if len(steps) < MIN_REASONING_STEPS:
        problems.append(
            f"{label} has {len(steps)} reasoning step(s); work through the metric's steps "
            f"(at least {MIN_REASONING_STEPS}) before scoring."
        )
    distinct = {c.score for c in s.candidates}
    if len(distinct) < MIN_CANDIDATES:
        problems.append(
            f"{label} considered {len(distinct)} distinct candidate score(s); weigh at least "
            f"{MIN_CANDIDATES} before deciding."
        )
    if s.candidates and s.score not in distinct:
        problems.append(f"{label}: the chosen score {s.score} is not one of the candidates.")
    for c in s.candidates:
        if not 1 <= c.score <= 5:
            problems.append(f"{label}: candidate score {c.score} is outside 1 to 5.")
        if not c.case_for.strip() or not c.case_against.strip():
            problems.append(f"{label}: candidate {c.score} needs both a case for and a case against.")
    if not s.rationale.strip():
        problems.append(f"{label}: rationale is empty; say why the chosen score won.")
    return problems


MIN_SENTENCE_WORDS = 4


def _sentences(text: str) -> list[str]:
    """Split a summary into sentences and list items, for the every-claim check."""
    return [s for s in split_sentences(text)
            if len(s.split()) >= MIN_SENTENCE_WORDS and not is_metadata_field(s)]


def check_findings(
    label: str, findings: list, metric: Metric | None, summary_text: str, source_text: str | None,
    leaks: LeakChecks | None = None, calibration: Calibration | None = None,
) -> tuple[list[str], list[tuple[str, str]] | None]:
    """Check findings against the texts and the metric's labels.

    With a ``calibration`` block, serious findings must also say what they change
    for the reader, and findings on review notes, notices or source banners are
    held to the rubric's limits (see ``calibration_problems``).

    Returns the problems, and the (label, severity) pairs the scoring rules count
    (None when the metric has no scoring rules).
    """
    problems = []
    for i, f in enumerate(findings, 1):
        if f.summary_quote and not _quote_found(f.summary_quote, summary_text):
            problems.append(f"{label} finding {i} summary_quote is not in the summary: "
                            f"\"{f.summary_quote[:120]}\". Copy it exactly.")
        if f.source_quote and not _quote_found(f.source_quote, source_text):
            problems.append(f"{label} finding {i} source_quote is not in the source: "
                            f"\"{f.source_quote[:120]}\". Copy it exactly.")
    scoring = metric.scoring if metric is not None else None
    if scoring is None:
        return problems, None

    valid = [lb.name for lb in scoring.labels]
    pairs = []
    for i, f in enumerate(findings, 1):
        lb = scoring.label(f.label.strip().lower())
        if lb is None:
            problems.append(f"{label} finding {i} has label '{f.label}'; use one of: {', '.join(valid)}.")
            continue
        if lb.kind == "ok" and f.severity != "none":
            problems.append(f"{label} finding {i} ('{lb.name}') is not a problem, so its severity must be none.")
        if lb.kind == "problem" and f.severity == "none":
            problems.append(f"{label} finding {i} ('{lb.name}') is a problem: give it a severity "
                            f"(minor, major or critical).")
        for field, rule in (("summary_quote", lb.summary_quote), ("source_quote", lb.source_quote)):
            if rule == "required" and not (getattr(f, field) or "").strip():
                problems.append(f"{label} finding {i} ('{lb.name}') needs a {field}.")
        pairs.append((lb.name, f.severity))
        problems.extend(_leak_finding_problems(f"{label} finding {i}", f, lb.name, metric, source_text, leaks))
        if calibration is not None and lb.kind == "problem":
            problems.extend(calibration_problems(f"{label} finding {i}", f, lb.name, metric.name,
                                                 summary_text, calibration))

    if scoring.required_labels_any and not any(n in scoring.required_labels_any for n, _ in pairs):
        problems.append(f"{label} has no findings of the kind this metric is built on "
                        f"({', '.join(scoring.required_labels_any)}). {scoring.unit}")

    if scoring.every_sentence_needs_finding:
        quotes = [_normalise(f.summary_quote).strip(" .\"'") for f in findings if f.summary_quote]
        for sentence in _sentences(summary_text):
            sent = _normalise(sentence).strip(" .\"'")
            if not any(q and (q in sent or sent in q) for q in quotes):
                problems.append(f"{label}: no finding covers the sentence \"{sentence[:120]}\". "
                                f"Classify every claim in the summary.")
    return problems, pairs


def _matches(patterns: list[str], text: str | None) -> bool:
    return bool(text) and any(re.search(p, text, re.IGNORECASE) for p in patterns)


def review_notes(text: str, markers: list[str]) -> list[str]:
    """The reviewer-facing notes in a summary: each runs from a marker to the end of its line."""
    notes = []
    for line in text.splitlines():
        for marker in markers:
            m = re.search(marker, line, re.IGNORECASE)
            if m:
                notes.append(line[m.start():])
                break
    return notes


def _inside_review_note(quote: str | None, notes: list[str]) -> bool:
    q = _normalise(quote or "").strip(" .\"'")
    return bool(q) and any(_quote_found(q, note) for note in notes)


def calibration_problems(
    where: str, f, label: str, metric: str, summary_text: str, cal: Calibration
) -> list[str]:
    """The rubric's calibration limits for one problem finding (see the rubric's ``calibration``)."""
    problems = []
    rank = SEVERITIES.index(f.severity) if f.severity in SEVERITIES else -1
    note = f.note or ""
    ri = cal.reader_impact
    if ri is not None and f.severity in ri.severities and ri.marker.lower() not in note.lower():
        problems.append(f"{where} ('{label}') is {f.severity}, so its note must say what it changes for the "
                        f"reader, after '{ri.marker}'. {ri.rule}")
    sr = cal.self_refuting
    if sr is not None and metric in sr.metrics and f.severity in sr.severities and _matches(sr.patterns, note):
        problems.append(f"{where} ('{label}') is {f.severity}, but its own note says the text is right or only "
                        f"worded awkwardly: \"{note[:120]}\". {sr.rule}")
    rn = cal.review_notes
    if (rn is not None and rn.max_severity in SEVERITIES and rank > SEVERITIES.index(rn.max_severity)
            and _inside_review_note(f.summary_quote, review_notes(summary_text, rn.markers))):
        problems.append(f"{where} ('{label}') quotes a review note and is {f.severity}; "
                            f"a review note finding is at most {rn.max_severity}. {rn.rule}")
    for block, quote in ((cal.notices, f.summary_quote), (cal.source_banners, f.source_quote)):
        if block is None or metric not in block.metrics or (block.labels and label not in block.labels):
            continue
        if _matches(block.patterns, quote):
            problems.append(f"{where} ('{label}') is about text that is not content to score: "
                            f"\"{(quote or '')[:120]}\". {block.rule}")
    return problems


def _leak_finding_problems(
    where: str, f, label: str, metric: Metric, source_text: str | None, leaks: LeakChecks | None
) -> list[str]:
    """A leak is judged against the source, and some leaks have a minimum severity."""
    kind = leaks.kind_for_label(metric.name, label) if leaks is not None else None
    if kind is None:
        return []
    problems = []
    quote = (f.summary_quote or "").strip()
    if quote and source_text and _quote_found(quote, source_text):
        problems.append(f"{where} ('{label}') quotes text that is in the source, so it is not a leak: "
                        f"\"{quote[:120]}\". Drop the finding, or quote only the words the source does not hold.")
    if (f.severity in SEVERITIES and kind.min_severity in SEVERITIES
            and SEVERITIES.index(f.severity) < SEVERITIES.index(kind.min_severity)):
        problems.append(f"{where} ('{label}') is {f.severity}, but a {kind.title.lower()} is at least "
                        f"{kind.min_severity}.")
    return problems


def _no_claim_problems(where: str, scores: list[CriterionScore], leaks: LeakChecks | None) -> list[str]:
    """``not_a_claim`` may only cover words that a leak finding under another metric records."""
    if leaks is None:
        return []
    leak_quotes = [_normalise(f.summary_quote).strip(" .\"'")
                   for s in scores for f in s.findings
                   if f.summary_quote and leaks.kind_for_label(s.criterion.strip().lower(), f.label.strip().lower())]
    leak_quotes = [q for q in leak_quotes if q]
    problems = []
    for s in scores:
        if s.criterion.strip().lower() != leaks.no_claim_metric:
            continue
        for i, f in enumerate(s.findings, 1):
            if f.label.strip().lower() != leaks.no_claim_label:
                continue
            q = _normalise(f.summary_quote or "").strip(" .\"'")
            if not q or not any(q in lq or lq in q for lq in leak_quotes):
                names = ", ".join(f"'{k.label}' ({k.metric})" for k in leaks.kinds)
                problems.append(f"{where}: '{s.criterion}' finding {i} ('{leaks.no_claim_label}') covers text that "
                                f"no leak finding records. Use it only for leaked words recorded as {names}; "
                                f"anything else is a claim to classify.")
    return problems


def describe_range(lo: int, hi: int) -> str:
    return str(lo) if lo == hi else f"{lo} to {hi}"


def _finding_problems(
    where: str, s: CriterionScore, metric: Metric | None, summary_text: str, source_text: str | None,
    leaks: LeakChecks | None = None, calibration: Calibration | None = None,
) -> list[str]:
    """Check the evidence behind one score, and that the score is one the evidence allows."""
    label = f"{where}: '{s.criterion}'"
    problems, pairs = check_findings(label, s.findings, metric, summary_text, source_text, leaks, calibration)
    if pairs is None:
        return problems
    (lo, hi), rule, counts = metric.scoring.allowed_range(pairs)
    if not lo <= s.score <= hi:
        found = ", ".join(f"{int(counts[k])} {k}" for k in ("critical", "major", "minor") if counts[k])
        problems.append(
            f"{label} is {s.score}, but its findings ({found or 'no problems'}) allow {describe_range(lo, hi)}: "
            f"{rule.why if rule else ''} Change the score, or correct the findings if they are wrong."
        )
    return problems


def _rubric_problems(where: str, scores: list[CriterionScore], verdict: str, rubric: Rubric) -> list[str]:
    """Every rubric metric scored exactly once, and the verdict follows the rubric's rule."""
    problems = []
    expected = rubric.metric_names
    given = [s.criterion.strip().lower() for s in scores]
    missing = [m for m in expected if m not in given]
    extra = sorted({g for g in given if g not in expected})
    repeated = sorted({g for g in given if given.count(g) > 1})
    if missing:
        problems.append(f"{where}: missing rubric metric(s): {', '.join(missing)}.")
    if extra:
        problems.append(
            f"{where}: metric(s) not in the rubric: {', '.join(extra)}. Score exactly: {', '.join(expected)}."
        )
    if repeated:
        problems.append(f"{where}: metric(s) scored more than once: {', '.join(repeated)}.")
    if not missing and not repeated:
        expected_verdict = rubric.verdict_for({s.criterion.strip().lower(): s.score for s in scores})
        if verdict != expected_verdict:
            problems.append(
                f"{where}: verdict is '{verdict}' but the rubric gives '{expected_verdict}' "
                f"({rubric.verdict_rule.description})"
            )
    return problems


def _refined_texts(
    report: EvaluationReport, ctx: EvalContext, problems: list[str]
) -> dict[str, str]:
    """Load the refined summaries the agent says it wrote (name -> text)."""
    if not report.refined_summaries:
        return {}
    if not ctx.refine:
        problems.append("refined_summaries is not empty, but refining is off for this run.")
        return {}
    texts: dict[str, str] = {}
    for name in report.refined_summaries:
        if not name.startswith("refined/"):
            problems.append(f"Refined summary '{name}' must be named 'refined/<file name>'.")
            continue
        if ctx.workspace_root is None:
            texts[name] = ""
            continue
        path = ctx.workspace_root / "output" / name
        if path.is_file():
            texts[name] = path.read_text(encoding="utf-8", errors="replace")
        else:
            problems.append(f"Refined summary '{name}' was not found at output/{name}.")
    return texts


@function_tool(name_override=SUBMIT_TOOL_NAME)
def submit_evaluation(ctx: RunContextWrapper[EvalContext], report: EvaluationReport) -> str:
    """Submit your finished evaluation. It is checked against the real files.

    If problems are found you get them back as a list: fix them and call this
    tool again. The run ends only when a submission is accepted.

    Args:
        report: The complete evaluation report.
    """
    state = ctx.context
    state.attempts += 1
    problems = validate(report, state)
    state.history.append(problems)
    if not problems:
        state.accepted = report
        return "ACCEPTED"
    if state.attempts >= state.max_rounds:
        state.accepted = report
        state.unresolved = problems
        return "ACCEPTED_WITH_UNRESOLVED_PROBLEMS (round limit reached)"
    listed = "\n".join(f"- {p}" for p in problems)
    return (
        f"REJECTED (attempt {state.attempts} of {state.max_rounds}). Fix these problems, "
        f"re-check your evaluation, and call {SUBMIT_TOOL_NAME} again:\n{listed}"
    )


def finish_when_accepted(
    ctx: RunContextWrapper[EvalContext], results: list[FunctionToolResult]
) -> ToolsToFinalOutputResult:
    """Stop the agent only once a submission has been accepted."""
    if any(r.tool.name == SUBMIT_TOOL_NAME for r in results) and ctx.context.accepted is not None:
        return ToolsToFinalOutputResult(is_final_output=True, final_output=ctx.context.accepted)
    return ToolsToFinalOutputResult(is_final_output=False)

