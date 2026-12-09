"""Render an evaluation report as one self-contained HTML page.

No scripts, no external files: the page opens straight from disk in any
browser. It shows every metric score for every summary (an overview grid, then
per source and per run), the verdict, the evidence and reasoning behind each
score, run-to-run comparisons, issues, and the self-check record.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape

from .report import (
    CriterionScore,
    EvaluationReport,
    PairwiseComparison,
    RunEvaluation,
    unreliable_runs,
)
from .rubric import Rubric

BAND_CLASS = {"Poor": "poor", "Fair": "fair", "Good": "good"}
VERDICT_LABEL = {"pass": "Pass", "needs_improvement": "Needs improvement", "fail": "Fail"}
RELATION_LABEL = {"equivalent": "Equivalent", "minor_differences": "Minor differences",
                  "materially_different": "Materially different"}

CSS = """
:root { --poor:#c0392b; --poor-bg:#fdecea; --fair:#b9770e; --fair-bg:#fef5e7; --good:#1e8449; --good-bg:#e9f7ef;
        --ink:#1f2328; --muted:#59636e; --line:#d8dee4; --bg:#f6f8fa; }
* { box-sizing: border-box; }
body { font: 15px/1.5 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color: var(--ink);
       margin: 0; background: var(--bg); }
main { max-width: 1100px; margin: 0 auto; padding: 24px; }
h1 { font-size: 26px; margin: 0 0 4px; } h2 { font-size: 20px; margin: 32px 0 12px; }
h3 { font-size: 17px; margin: 20px 0 8px; } .muted { color: var(--muted); }
.card { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 16px 20px; margin: 12px 0; }
.stats { display: flex; gap: 12px; flex-wrap: wrap; margin: 16px 0; }
.stat { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 10px 16px; min-width: 130px; }
.stat b { display: block; font-size: 22px; }
table { border-collapse: collapse; width: 100%; background: #fff; }
th, td { border: 1px solid var(--line); padding: 6px 10px; text-align: left; vertical-align: top; }
th { background: var(--bg); font-weight: 600; }
td.score { text-align: center; font-weight: 700; font-size: 17px; width: 90px; }
.poor { color: var(--poor); background: var(--poor-bg); } .fair { color: var(--fair); background: var(--fair-bg); }
.good { color: var(--good); background: var(--good-bg); }
.badge { display: inline-block; border-radius: 12px; padding: 1px 10px; font-size: 13px; font-weight: 600; }
.badge.pass { color: var(--good); background: var(--good-bg); }
.badge.needs_improvement { color: var(--fair); background: var(--fair-bg); }
.badge.fail { color: var(--poor); background: var(--poor-bg); }
.badge.unreliable { color: #fff; background: var(--fair); }
.alert { border-left: 5px solid var(--fair); background: var(--fair-bg); }
.metrics { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }
.metric { border: 1px solid var(--line); border-radius: 8px; padding: 12px; background: #fff; }
.metric .big { font-size: 28px; font-weight: 700; } .metric .name { font-weight: 600; text-transform: capitalize; }
.pips { display: flex; gap: 3px; margin: 6px 0; } .pip { width: 18%; height: 6px; border-radius: 3px; background: var(--line); }
.pip.on.poor, .pip.on.fair, .pip.on.good { background: currentColor; }
details { margin-top: 8px; } summary { cursor: pointer; color: var(--muted); }
.findings td:first-child { white-space: nowrap; } q { font-style: italic; }
.sev-major, .sev-critical { color: var(--poor); font-weight: 600; } .sev-minor { color: var(--fair); }
.sev-none { color: var(--good); }
ul.tight { margin: 4px 0; padding-left: 20px; }
footer { margin: 32px 0 8px; font-size: 13px; color: var(--muted); }
"""


def _e(text) -> str:
    return escape("" if text is None else str(text))


def _band(score: int, rubric: Rubric | None) -> str:
    if rubric is not None:
        return rubric.band_for(score)
    return "Poor" if score <= 2 else "Fair" if score == 3 else "Good"


def _label(score: int, rubric: Rubric | None) -> str:
    return rubric.scale.labels.get(str(score), "") if rubric is not None else ""


def _label_with_band(score: int, rubric: Rubric | None) -> str:
    label, band = _label(score, rubric), _band(score, rubric)
    return band if not label else label if label == band else f"{label} ({band} band)"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _metric_order(report: EvaluationReport, rubric: Rubric | None) -> list[str]:
    names = list(rubric.metric_names) if rubric is not None else []
    for ev in report.evaluations:
        for run in ev.runs:
            for s in run.scores:
                key = s.criterion.strip().lower()
                if key not in names:
                    names.append(key)
    return names


def _scores_by_name(run: RunEvaluation) -> dict[str, CriterionScore]:
    return {s.criterion.strip().lower(): s for s in run.scores}


def _verdict(v: str, unreliable: bool = False) -> str:
    badge = f'<span class="badge {_e(v)}">{_e(VERDICT_LABEL.get(v, v))}</span>'
    if unreliable:
        badge += (' <span class="badge unreliable" title="This report never passed the self-check: '
                  'see the unresolved problems below">Unreliable</span>')
    return badge


def _score_cell(s: CriterionScore | None, rubric: Rubric | None) -> str:
    if s is None:
        return '<td class="score muted">–</td>'
    band = _band(s.score, rubric)
    return (f'<td class="score {BAND_CLASS.get(band, "")}" title="{_e(_label(s.score, rubric))} ({_e(band)})">'
            f"{s.score}</td>")


def _overview(report: EvaluationReport, metrics: list[str], rubric: Rubric | None,
              unreliable: set[tuple[str, str]]) -> str:
    head = "".join(f"<th>{_e(m.capitalize())}</th>" for m in metrics)
    rows = []
    for ev in report.evaluations:
        for run in ev.runs:
            by = _scores_by_name(run)
            cells = "".join(_score_cell(by.get(m), rubric) for m in metrics)
            run_label = f"Run{run.run}" if run.run is not None else "–"
            rows.append(f"<tr><td>{_e(ev.source_file)}</td><td>{_e(run.summary_file)}</td><td>{_e(run_label)}</td>"
                        f"{cells}<td>{_verdict(run.verdict, (ev.source_file, run.summary_file) in unreliable)}</td>"
                        f"<td>{len(run.issues)}</td></tr>")
    return (f"<table><thead><tr><th>Source</th><th>Summary</th><th>Run</th>{head}<th>Verdict</th>"
            f"<th>Issues</th></tr></thead><tbody>{''.join(rows)}</tbody></table>")


def _metric_card(s: CriterionScore, rubric: Rubric | None) -> str:
    band = _band(s.score, rubric)
    cls = BAND_CLASS.get(band, "")
    pips = "".join(f'<span class="pip {"on " + cls if i <= s.score else ""}"></span>' for i in range(1, 6))
    parts = [
        f'<div class="metric"><div class="name">{_e(s.criterion)}</div>',
        f'<div class="{cls}" style="background:none"><span class="big">{s.score}</span>/5 '
        f'· {_e(_label_with_band(s.score, rubric))}<div class="pips">{pips}</div></div>',
        f"<div>{_e(s.rationale)}</div>",
    ]
    if s.findings:
        rows = "".join(
            f'<tr><td>{_e(f.label)}</td><td class="sev-{_e(f.severity)}">{_e(f.severity)}</td>'
            f"<td>{'<q>' + _e(f.summary_quote) + '</q>' if f.summary_quote else ''}"
            f"{'<br><span class=muted>source:</span> <q>' + _e(f.source_quote) + '</q>' if f.source_quote else ''}"
            f"<br>{_e(f.note)}</td></tr>"
            for f in s.findings)
        parts.append(f"<details><summary>Evidence ({_plural(len(s.findings), 'finding')})</summary>"
                     f'<table class="findings"><tr><th>Label</th><th>Severity</th><th>Detail</th></tr>{rows}'
                     "</table></details>")
    if s.reasoning:
        steps = "".join(f"<li>{_e(step)}</li>" for step in s.reasoning)
        parts.append(f"<details><summary>Reasoning ({_plural(len(s.reasoning), 'step')})</summary><ol class=tight>{steps}</ol>"
                     "</details>")
    if s.candidates:
        cands = "".join(
            f"<li><b>{c.score}{' ✔' if c.score == s.score else ''}</b>: for: {_e(c.case_for)} "
            f"<span class=muted>against:</span> {_e(c.case_against)}</li>" for c in s.candidates)
        parts.append(f"<details><summary>Scores considered</summary><ul class=tight>{cands}</ul></details>")
    parts.append("</div>")
    return "".join(parts)


def _run_section(run: RunEvaluation, metrics: list[str], rubric: Rubric | None, unreliable: bool = False) -> str:
    by = _scores_by_name(run)
    cards = "".join(_metric_card(by[m], rubric) for m in metrics if m in by)
    out = [f'<div class="card"><h3>{_e(run.summary_file)} {_verdict(run.verdict, unreliable)}</h3>',
           f'<div class="metrics">{cards}</div>']
    if run.issues:
        items = []
        for i in run.issues:
            quotes = ""
            if i.summary_quote:
                quotes += f"<br><span class=muted>summary:</span> <q>{_e(i.summary_quote)}</q>"
            if i.source_quote:
                quotes += f"<br><span class=muted>source:</span> <q>{_e(i.source_quote)}</q>"
            items.append(f"<li><b>{_e(i.kind)}</b>: {_e(i.explanation)}{quotes}</li>")
        out.append(f"<h4>Issues ({len(run.issues)})</h4><ul class=tight>{''.join(items)}</ul>")
    out.append("</div>")
    return "".join(out)


CITATION_VERDICT = {"accurate": ("Accurate", "good"), "partly_accurate": ("Partly accurate", "fair"),
                    "inaccurate": ("Inaccurate", "poor"), "unsupported": ("Unsupported", "poor"),
                    "not_judged": ("Not judged", "")}


def _pct_cell(x: float | None, detail: str = "") -> str:
    if x is None:
        return '<td class="score muted">n/a</td>'
    cls = "good" if x >= 0.9 else "fair" if x >= 0.7 else "poor"
    return f'<td class="score {cls}">{x:.0%}<div class="muted" style="font-size:12px">{_e(detail)}</div></td>'


def _citations_section(results: list) -> str:
    """Citation precision: a figure per summary, then every citation that is not accurate."""
    rows = []
    for r in results:
        bad = sum(v for k, v in r.by_verdict.items() if k != "accurate")
        rows.append(f"<tr><td>{_e(r.source_file)}</td><td>{_e(r.summary_file)}</td><td>{r.citations}</td>"
                    f"{_pct_cell(r.precision, f'{r.supporting_refs} of {r.cited_refs} cited parts')}"
                    f"{_pct_cell(r.claim_accuracy, f'{r.accurate_claims} of {r.cited_claims} sentences')}"
                    f"<td>{bad}</td></tr>")
    out = ["<h2>Citation precision</h2>",
           ('<p class="muted">Citation precision: cited source parts that support their sentence, out of all '
            "cited parts. Claim accuracy: cited sentences whose citation is fully accurate.</p>"),
           ("<table><thead><tr><th>Source</th><th>Summary</th><th>Citations</th><th>Citation precision</th>"
            f"<th>Claim accuracy</th><th>Not accurate</th></tr></thead><tbody>{''.join(rows)}</tbody></table>")]
    for r in results:
        items = []
        for c in r.observations:
            label, cls = CITATION_VERDICT.get(c.verdict, (c.verdict, ""))
            extra = []
            if c.unsupporting_refs:
                extra.append(f"does not support it: {', '.join(c.unsupporting_refs)}")
            if c.should_cite:
                extra.append(f"should also cite: {', '.join(c.should_cite)}")
            reasoning = (f"<details><summary>Reasoning</summary><p>{_e(c.reasoning)}</p></details>"
                         if c.reasoning else "")
            items.append(f'<li><span class="badge {cls}">{_e(label)}</span> <b>{_e(" ".join(c.citations))}</b> '
                         f"<q>{_e(c.sentence)}</q>"
                         + (f"<br>{_e(c.observation)}" if c.observation else "")
                         + (f"<br><span class=muted>{_e('; '.join(extra))}</span>" if extra else "")
                         + reasoning + "</li>")
        body = (f"<ul class=tight>{''.join(items)}</ul>" if items
                else "<p>Every citation points to the parts of the source that say it.</p>")
        if r.uncited_sentences:
            body += (f"<details><summary>Sentences with no citation ({len(r.uncited_sentences)})</summary>"
                     "<ul class=tight>" + "".join(f"<li>{_e(s)}</li>" for s in r.uncited_sentences)
                     + "</ul></details>")
        if r.errors:
            body += "<p><b>Errors:</b></p><ul class=tight>" + "".join(f"<li>{_e(e)}</li>" for e in r.errors) + "</ul>"
        out.append(f'<div class="card"><h3>Citation observations: {_e(r.summary_file)}</h3>{body}</div>')
    return "".join(out)


def _consistency_section(results: list) -> str:
    """Citation consistency across runs: the figure per source, then the spreadsheet-style table."""
    from .citation_consistency import GRID_CSS, grid_table, summary_tiles

    out = ["<h2>Citation consistency across runs</h2>",
           '<p class="muted">The runs of each source are compared with each other only, not with the source.</p>',
           f"<style>{GRID_CSS}</style>"]
    for r in results:
        page = f' · full table: <a href="{_e(r.page)}">{_e(r.page)}</a>' if r.page else ""
        out.append(f'<div class="card"><h3>{_e(r.source_file)}: {_e(" vs ".join(r.runs))}</h3>'
                   f'<div class="muted">{_e(", ".join(r.summary_files))}{page}</div>{summary_tiles(r)}'
                   + (f"<p><b>Citations across runs:</b> {_e(r.overall)}</p>" if r.overall else "")
                   + (f"<p><b>How different the runs are:</b> {_e(r.how_different)}</p>" if r.how_different else "")
                   + (f"<p><b>Errors:</b> {_e('; '.join(r.errors))}</p>" if r.errors else "")
                   + grid_table(r) + "</div>")
    return "".join(out)


def _semantic_section(results: list) -> str:
    """Semantic judgment: per source, what each pair of runs has in common and what is in one run only.

    The comparison in short and the differences are shown here; every sentence side by
    side is on the tool's own page, which this section links to.
    """
    from .semantic_judgment import SEMANTIC_CSS, matrix_table, pair_section

    out = ["<h2>Semantic judgment across runs</h2>",
           '<p class="muted">Every sentence of each run is checked against the other run: does the other run '
           "state the same point? The runs are compared with each other only, not with the source.</p>",
           f"<style>{SEMANTIC_CSS}</style>"]
    for r in results:
        page = (f' · every sentence, side by side: <a href="{_e(r.page)}">{_e(r.page)}</a>' if r.page else "")
        models = r.model + (f" · verdicts: {r.judge_model}" if r.judge_model else "")
        out.append(f'<div class="card"><h3>{_e(r.source_file)}: {_e(" vs ".join(r.runs))}</h3>'
                   f'<div class="muted">{_e(", ".join(r.summary_files))} · {_e(models)}{page}</div>'
                   + (matrix_table(r) if len(r.pairs) > 1 else "")
                   + "".join(pair_section(p, full=False) for p in r.pairs)
                   + (f"<p><b>Problems:</b> {_e(' '.join(r.errors))}</p>" if r.errors else "") + "</div>")
    return "".join(out)


def _comparison(c: PairwiseComparison) -> str:
    def items(title, values):
        return (f"<p><b>{_e(title)}</b></p><ul class=tight>{''.join(f'<li>{_e(v)}</li>' for v in values)}</ul>"
                if values else "")
    better = f"<p>Better run: <b>{_e(c.better_run)}</b></p>" if c.better_run else "<p>No better run (tie).</p>"
    return (f'<div class="card"><h3>{_e(c.run_a)} vs {_e(c.run_b)}: '
            f"{_e(RELATION_LABEL.get(c.relation, c.relation))}</h3><p>{_e(c.explanation)}</p>{better}"
            + items("Shared points", c.shared_points) + items(f"Only in {c.run_a}", c.only_in_a)
            + items(f"Only in {c.run_b}", c.only_in_b) + items("Contradictions", c.contradictions) + "</div>")


def _trend_table(runs: list[RunEvaluation], metrics: list[str], rubric: Rubric | None) -> str:
    """Each metric across the runs of one source, side by side."""
    head = "".join(f"<th>{_e(f'Run{r.run}' if r.run is not None else r.summary_file)}</th>" for r in runs)
    rows = []
    for m in metrics:
        cells = "".join(_score_cell(_scores_by_name(r).get(m), rubric) for r in runs)
        rows.append(f"<tr><td>{_e(m.capitalize())}</td>{cells}</tr>")
    verdicts = "".join(f"<td>{_verdict(r.verdict)}</td>" for r in runs)
    return (f"<table><thead><tr><th>Metric</th>{head}</tr></thead><tbody>{''.join(rows)}"
            f"<tr><td>Verdict</td>{verdicts}</tr></tbody></table>")


def render_html(
    report: EvaluationReport,
    rubric: Rubric | None = None,
    *,
    attempts: int | None = None,
    unresolved: list[str] | None = None,
    not_evaluated: dict[str, tuple[str, list[str]]] | None = None,
    citations: list | None = None,
    consistency: list | None = None,
    semantic: list | None = None,
    semantic_skipped: str | None = None,
    faithfulness: list | None = None,
    faithfulness_skipped: str | None = None,
    chosen: tuple[str, ...] = (),
    not_chosen: tuple[str, ...] = (),
    title: str = "Summary evaluation report",
    generated_at: str | None = None,
) -> str:
    from .render import NO_SCORING_NOTE
    from .tool_choice import SCORING_TOOL

    scoring = SCORING_TOOL not in not_chosen  # False = the user left summary scoring out of this run
    metrics = _metric_order(report, rubric)
    runs = [run for ev in report.evaluations for run in ev.runs]
    counts = {v: sum(r.verdict == v for r in runs) for v in VERDICT_LABEL}
    unreliable = unreliable_runs(report, unresolved or [])
    stamp = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    body = [f"<h1>{_e(title)}</h1>",
            f'<div class="muted">{_e(rubric.name if rubric else "Scoring rubric")} · generated {_e(stamp)}</div>']
    if rubric is not None and scoring:
        scale = ", ".join(f"{k} {v}" for k, v in rubric.scale.labels.items())
        body.append(f'<div class="muted">Scale: {_e(scale)}. Verdict: {_e(rubric.verdict_rule.description)}</div>')
    from .faithfulness import glance_html

    body.append(glance_html(semantic, faithfulness))
    if not_chosen:
        body.append(f'<div class="card"><b>Tools chosen for this run:</b> {_e(", ".join(chosen) or "none")}<br>'
                    f'<b>Not chosen, so not run:</b> {_e(", ".join(not_chosen))}</div>')
    stats = [("Sources", len(report.evaluations)), ("Summaries", len(runs))] + (
        [(VERDICT_LABEL[v], counts[v]) for v in VERDICT_LABEL] if scoring else [])
    body.append('<div class="stats">' + "".join(f'<div class="stat"><b>{n}</b>{_e(k)}</div>' for k, n in stats)
                + "</div>")

    if unreliable:
        body.append('<div class="card alert"><b>Incomplete evaluation.</b> The report never passed the '
                    f"self-check, so {len(unreliable)} verdict(s) marked Unreliable rest on evidence that "
                    "failed the checks. See the unresolved problems at the end.</div>")
    if not_evaluated:
        items = "".join(f"<li><b>{_e(src)}</b>: {_e(why)}. Summaries not scored: "
                        f"{_e(', '.join(sums) or 'none')}.</li>" for src, (why, sums) in not_evaluated.items())
        body.append('<div class="card alert"><b>Not evaluated: the source looks unreadable.</b>'
                    f"<ul class=tight>{items}</ul></div>")
    if scoring:
        body.append("<h2>All scores</h2>" + _overview(report, metrics, rubric, unreliable))
    else:  # the files that were looked at, without scores
        rows = "".join(f"<tr><td>{_e(ev.source_file)}</td><td>{_e(run.summary_file)}</td>"
                       f"<td>{_e(run.run or '')}</td><td>Not scored</td></tr>"
                       for ev in report.evaluations for run in ev.runs)
        body.append(f'<h2>Summaries</h2><div class="card"><p>{_e(NO_SCORING_NOTE)}</p></div>'
                    "<table><thead><tr><th>Source</th><th>Summary</th><th>Run</th><th>Summary scoring</th></tr>"
                    f"</thead><tbody>{rows}</tbody></table>")
    for ev in report.evaluations if scoring else []:
        body.append(f"<h2>{_e(ev.source_file)}</h2>")
        if len(ev.runs) > 1:
            body.append(_trend_table(ev.runs, metrics, rubric))
        if ev.trend:
            body.append(f'<p><b>Trend across runs:</b> {_e(ev.trend)}</p>')
        body += [_comparison(c) for c in ev.comparisons]
        body += [_run_section(run, metrics, rubric, (ev.source_file, run.summary_file) in unreliable)
                 for run in ev.runs]

    if citations:
        body.append(_citations_section(citations))
    if consistency:
        body.append(_consistency_section(consistency))
    if semantic:
        body.append(_semantic_section(semantic))
    elif semantic_skipped:
        body.append('<h2>Semantic judgment across runs</h2>'
                    f'<div class="card"><p><b>Not run.</b> {_e(semantic_skipped)}</p></div>')
    if faithfulness:
        from .faithfulness import html_section

        body.append(html_section(faithfulness))
    elif faithfulness_skipped:
        body.append('<h2>Source faithfulness</h2>'
                    f'<div class="card"><p><b>Not run.</b> {_e(faithfulness_skipped)}</p></div>')

    if report.unmatched_sources or report.unmatched_summaries:
        items = [f"<li>Source with no summary: {_e(s)}</li>" for s in report.unmatched_sources]
        items += [f"<li>Summary with no source: {_e(s)}</li>" for s in report.unmatched_summaries]
        body.append(f"<h2>Unmatched files</h2><ul>{''.join(items)}</ul>")
    if report.refined_summaries:
        body.append("<h2>Refined summaries written</h2><ul>"
                    + "".join(f"<li>{_e(s)}</li>" for s in report.refined_summaries) + "</ul>")

    sc = [f"<h2>Self-improvement</h2><div class=card><p><b>Self-critique:</b> {_e(report.self_critique)}</p>"]
    if attempts is not None:
        sc.append(f"<p>Self-check submissions: {attempts}</p>")
    if unresolved:
        sc.append("<p><b>Problems still unresolved at the round limit:</b></p><ul class=tight>"
                  + "".join(f"<li>{_e(p)}</li>" for p in unresolved) + "</ul>")
    if report.lessons:
        sc.append("<p><b>Lessons recorded for next time:</b></p><ul class=tight>"
                  + "".join(f"<li>{_e(lesson)}</li>" for lesson in report.lessons) + "</ul>")
    body.append("".join(sc) + "</div>")
    body.append("<footer>Written by RSIEvaluator.</footer>")

    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{_e(title)}</title><style>{CSS}</style></head><body><main>"
            + "\n".join(body) + "</main></body></html>\n")
