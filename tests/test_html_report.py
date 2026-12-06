"""The HTML report: every metric score is shown, the page is self-contained, and the tool writes it."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from reports import good_report

from agents.tool_context import ToolContext
from rsi_eval.discovery import load_tools
from rsi_eval.inventory import build_inventory
from rsi_eval.render_html import render_html
from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.self_check import EvalContext

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


class Cells(HTMLParser):
    """Collects the text of every row of the first table (the all-scores overview)."""

    def __init__(self):
        super().__init__()
        self.rows, self._row, self._in_cell, self._tables = [], None, False, 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._tables += 1
        if self._tables == 1 and tag == "tr":
            self._row = []
        if self._tables == 1 and tag in ("td", "th"):
            self._in_cell = True
            self._row.append("")

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self._in_cell = False
        if self._tables == 1 and tag == "tr":
            self.rows.append([c.strip() for c in self._row])

    def handle_data(self, data):
        if self._in_cell and self._row is not None:
            self._row[-1] += data


def test_overview_shows_every_metric_score(rubric):
    report = good_report()
    page = render_html(report, rubric)
    parser = Cells()
    parser.feed(page)
    header, *rows = parser.rows
    assert header == ["Source", "Summary", "Run", "Coherence", "Fluency", "Relevance", "Consistency",
                      "Verdict", "Issues"]
    expected = []
    for ev in report.evaluations:
        for run in ev.runs:
            by = {s.criterion: str(s.score) for s in run.scores}
            expected.append([ev.source_file, run.summary_file, f"Run{run.run}",
                             by["coherence"], by["fluency"], by["relevance"], by["consistency"]])
    assert [r[:7] for r in rows] == expected
    assert rows[1][7] == "Fail" and rows[0][7] == "Pass"


def test_page_has_details_and_is_self_contained(rubric):
    page = render_html(good_report(), rubric, attempts=2, unresolved=["one thing left"])
    assert page.startswith("<!DOCTYPE html>")
    assert "<script" not in page and not re.search(r'(src|href)="(https?:)?//', page)
    assert "Run1</th><th>Run2" in page  # metric-by-run table for the source with two runs
    assert "beat its production forecast" in page and "Scores considered" in page
    assert "Evidence (5 findings)" in page
    assert "solar_report_Run1_summary.txt vs solar_report_Run2_summary.txt: Materially different" in page
    assert "Self-check submissions: 2" in page and "one thing left" in page


def test_text_is_escaped(rubric):
    report = good_report()
    report.self_critique = "<script>alert('x')</script> & more"
    page = render_html(report, rubric)
    assert "<script>" not in page and "&lt;script&gt;" in page and "&amp; more" in page


def test_tool_writes_the_page_into_the_workspace(sample_dirs, rubric, tmp_path):
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "write_html_report")
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), rubric=rubric, workspace_root=tmp_path)
    args = json.dumps({"report": good_report().model_dump(), "file_name": "../draft report.html"})
    out = await_tool(tool, ctx, args)
    assert out.startswith("Wrote output/draft_report.html: 2 source(s), 3 summary(ies), 12 metric scores")
    assert (tmp_path / "output" / "draft_report.html").read_text().startswith("<!DOCTYPE html>")
    assert not (tmp_path / "draft report.html").exists()


def await_tool(tool, ctx, args):
    import asyncio

    return asyncio.run(tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=args), args))
