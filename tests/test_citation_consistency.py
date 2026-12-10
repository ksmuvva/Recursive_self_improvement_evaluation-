"""Tool three: citation consistency. A model compares the runs' citations; code numbers lines and draws the grid."""

import json
import shutil
from pathlib import Path

import pytest
from agents.tool_context import ToolContext
from reports import good_report

from rsi_eval.citation_consistency import (
    ConsistencyRow,
    OpenAIConsistencyJudge,
    RunCell,
    build_report,
    compare_runs,
    number_lines,
    page_name,
    render_page,
)
from rsi_eval.citations import DEFAULT_CITATION_CONFIG, load_citation_config
from rsi_eval.discovery import load_tools
from rsi_eval.inventory import build_inventory
from rsi_eval.render import render_markdown
from rsi_eval.render_html import render_html
from rsi_eval.self_check import EvalContext, validate

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "interview"
SOURCE = "Source-0000-1111-2222-3333.json"

RUN1 = ("The Applicant fears Adamu and his group. [AIR Question 36-37] "
        "The group killed the Applicant's father. [AIR Question 41-43] "
        "The Applicant escaped from the group. [AIR Question 50]")
RUN2 = ("The Applicant is afraid of Adamu's group. [AIR Question 36-38] "
        "The group killed the Applicant's father. [AIR Question 90] "
        "The Applicant stayed in another town. [AIR Question 53]")


def _runs():
    return [number_lines("Run1", "a_run1.txt", RUN1), number_lines("Run2", "a_run2.txt", RUN2)]


def _cell(run, ids, cite):
    return RunCell(run=run, line_ids=ids, citations=cite)


ROWS = [
    ConsistencyRow(statement="Fear of Adamu's group", verdict="partly_consistent",
                   cells=[_cell("Run1", ["Run1-L1"], "[AIR Question 36-37]"),
                          _cell("Run2", ["Run2-L1"], "[AIR Question 36-38]")],
                   difference="Run2 adds Q38."),
    ConsistencyRow(statement="Father killed", verdict="inconsistent",
                   cells=[_cell("Run1", ["Run1-L2"], "[AIR Question 41-43]"),
                          _cell("Run2", ["Run2-L2"], "[AIR Question 90]")],
                   difference="Different questions for the same fact."),
    ConsistencyRow(statement="Escape", verdict="only_in_some_runs",
                   cells=[_cell("Run1", ["Run1-L3"], "[AIR Question 50]"), _cell("Run2", [], "")],
                   difference="Run2 does not mention the escape."),
]


class FakeJudge:
    def __init__(self, rows=ROWS, error=None):
        self.rows, self.error, self.seen = rows, error, None

    async def compare(self, runs):
        self.seen = runs
        if self.error:
            raise self.error
        return self.rows, "Citations mostly differ.", "Run2 drops the escape.", "Matched by meaning."


# --- code: number, place back, count ---------------------------------------------------


def test_lines_are_numbered_per_run_and_metadata_is_left_out():
    run = number_lines("Run2", "x", "Name: Sam Example\n" + RUN2)
    assert [i for i, _ in run.lines] == ["Run2-L1", "Run2-L2", "Run2-L3"]
    assert run.lines[1][1] == "The group killed the Applicant's father. [AIR Question 90]"


def test_report_puts_exact_text_back_and_lists_lines_the_model_missed():
    rep = build_report("s.json", _runs(), ROWS, "o", "d", "r", [])
    first = rep.rows[0]
    assert first.cells[1].text == "The Applicant is afraid of Adamu's group. [AIR Question 36-38]"
    # Run2-L3 was not placed in any row: code adds it rather than dropping it.
    missed = [r for r in rep.rows if r.verdict == "not_placed"]
    assert len(missed) == 1 and missed[0].cells[1].line_ids == ["Run2-L3"] and missed[0].cells[0].text == ""
    # consistency = consistent / (consistent + partly + inconsistent) = 0 / 2
    assert rep.by_verdict["inconsistent"] == 1 and rep.by_verdict["not_placed"] == 1 and rep.consistency == 0.0


def test_a_line_id_from_another_run_is_not_trusted():
    bad = [ConsistencyRow(statement="x", verdict="consistent", difference="",
                          cells=[_cell("Run1", ["Run2-L1", "Run1-L9"], ""), _cell("Run2", ["Run2-L1"], "")])]
    rep = build_report("s", _runs(), bad, "", "", "", [])
    assert rep.rows[0].cells[0].line_ids == [] and rep.rows[0].cells[1].line_ids == ["Run2-L1"]


async def test_a_failed_model_call_is_reported_and_every_line_listed():
    rep = await compare_runs("s", _runs(), FakeJudge(error=RuntimeError("rate limited")))
    assert "rate limited" in rep.errors[0] and rep.by_verdict["not_placed"] == 6 and rep.consistency is None


def test_page_is_named_after_the_runs():
    assert page_name("folder/Source-1 2.json", ["Run1", "Run2", "Run3"]) == \
        "citation_consistency_Source-1_2_run1_run2_run3.html"


def test_page_is_a_spreadsheet_style_table():
    page = render_page(build_report("s", _runs(), ROWS, "o", "d", "r", []))
    assert '<table class="grid">' in page and "<th>Run1 citation</th>" in page and "<th>Run2 text</th>" in page
    assert "<th>A</th>" in page and "Partly consistent" in page and "(absent)" in page


# --- the model step ------------------------------------------------------------------


async def test_the_model_judge_runs_through_compare_runs():
    from test_citations import FakeClient

    rows = [r.model_dump() for r in ROWS]
    answer = {"reasoning": "Line 1 of each run is about fear of Adamu.", "rows": rows,
              "overall": "The runs cite differently.", "how_different": "Run2 drops the escape."}
    client = FakeClient(answer)
    rep = await compare_runs("s", _runs(), OpenAIConsistencyJudge("gpt-test", client=client))
    assert rep.errors == [] and rep.rows[1].verdict == "inconsistent" and rep.reasoning.startswith("Line 1")
    request = client.requests[-1]
    assert "Run2-L2" in request["input"] and "only_in_some_runs" in request["input"]  # numbered lines, verdict rules
    assert request["text"]["format"]["strict"] and request["reasoning"] == {"effort": "high"}


async def test_a_reply_that_breaks_the_schema_is_reported_not_lost():
    from test_citations import FakeClient

    bad = {"reasoning": "", "rows": [{"statement": "x", "cells": [], "verdict": "maybe", "difference": ""}],
           "overall": "", "how_different": ""}
    rep = await compare_runs("s", _runs(), OpenAIConsistencyJudge("gpt-test", client=FakeClient(bad)))
    assert rep.errors and "ValidationError" in rep.errors[0]
    assert all(g.verdict == "not_placed" for g in rep.rows)  # every line still listed


# --- the tool, the self-check and the reports ------------------------------------------


@pytest.fixture
def two_runs(tmp_path):
    src, sums = tmp_path / "sources", tmp_path / "summaries"
    shutil.copytree(FIXTURE / "sources", src)
    shutil.copytree(FIXTURE / "summaries", sums)
    run1 = json.loads((sums / "Summary-0000-1111-2222-3333._run1.json").read_text())
    run1["acsSummaryData"]["fear_of_harm"] = "The Applicant said the group kills people. [AIR Question 37]"
    (sums / "Summary-0000-1111-2222-3333._run2.json").write_text(json.dumps(run1))
    return build_inventory(src, sums), tmp_path


async def _call(ctx, **args):
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "citation_consistency")
    raw = json.dumps(args)
    return await tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=raw), raw)


async def test_tool_compares_the_runs_and_writes_the_page(two_runs):
    inv, root = two_runs
    judge = FakeJudge()
    ctx = EvalContext(inventory=inv, consistency_judge=judge, consistency_required=True, workspace_root=root)
    out = json.loads(await _call(ctx, source_file=SOURCE))
    assert [r.label for r in judge.seen] == ["Run1", "Run2"]
    assert out["page"] == "output/citation_consistency_Source-0000-1111-2222-3333_run1_run2.html"
    assert (root / out["page"]).read_text().startswith("<!DOCTYPE html>")
    assert {r["verdict"] for r in out["not_consistent"]} >= {"inconsistent", "only_in_some_runs"}
    assert SOURCE in ctx.consistency_results


async def test_tool_explains_when_it_cannot_compare(two_runs):
    inv, _ = two_runs
    assert "No model is configured" in await _call(EvalContext(inventory=inv), source_file=SOURCE)
    one = build_inventory(FIXTURE / "sources", FIXTURE / "summaries")
    assert "needs two or more" in await _call(EvalContext(inventory=one, consistency_judge=FakeJudge()),
                                              source_file=SOURCE)
    assert "Unknown source" in await _call(EvalContext(inventory=inv), source_file="x")


def test_self_check_asks_for_uncompared_runs_with_citations(sample_dirs):
    cfg = load_citation_config(ROOT / DEFAULT_CITATION_CONFIG)
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), citation_config=cfg, consistency_required=True)
    report = good_report()
    assert not any("citation_consistency" in p for p in validate(report, ctx))  # the sample has no citations
    run1 = report.evaluations[0].runs[0].summary_file
    ctx.inventory.summaries[[s.rel for s in ctx.inventory.summaries].index(run1)].text += " [AIR Question 1]"
    assert any("Run citation_consistency" in p for p in validate(report, ctx))


def test_reports_show_citation_consistency(sample_dirs):
    rep = build_report("solar_report.md", _runs(), ROWS, "Citations mostly differ.", "d", "r", [])
    rep.page = "citation_consistency_solar_report_run1_run2.html"
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), consistency_results={"solar_report.md": rep})
    md = render_markdown(good_report(), ctx)
    assert "## Citation consistency across runs" in md and "Different questions for the same fact." in md
    page = render_html(good_report(), consistency=[rep])
    assert "<h2>Citation consistency across runs</h2>" in page and '<table class="grid">' in page
