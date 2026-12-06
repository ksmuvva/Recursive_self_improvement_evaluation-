"""Regression tests for the live run where the source was read as one word.

The fixture copies the structure of the real interview files (a short top-level
"source" metadata field, nested claimant details, a list of numbered questions
and answers; a summary of "Label: value" fields whose sentences cite
"[AIR Question N]"), with invented content.
"""

import json
from pathlib import Path

import pytest
from reports import good_report

from rsi_eval.agent import AgentOptions
from rsi_eval.cases import is_metadata_field, split_sentences
from rsi_eval.inventory import build_inventory, source_problem
from rsi_eval.local_mode import recent_lessons
from rsi_eval.render import render_markdown
from rsi_eval.render_html import render_html
from rsi_eval.report import unreliable_runs
from rsi_eval.runner import RunSettings, run_evaluation
from rsi_eval.self_check import EvalContext, _sentences

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "interview"
SOURCE = "Source-0000-1111-2222-3333.json"
SUMMARY = "Summary-0000-1111-2222-3333._run1.json"


@pytest.fixture
def interview():
    return build_inventory(FIXTURE / "sources", FIXTURE / "summaries")


def test_every_question_and_answer_reaches_the_text(interview):
    raw = json.loads((FIXTURE / "sources" / SOURCE).read_text())
    text = interview.source_text(SOURCE)
    for qa in raw["acsInterviewData"]["interview_questions"]:
        assert f"# Interview questions {qa['number']}\nQuestion: {qa['question']}\nAnswer: {qa['answer']}" in text
    assert interview.suggested_pairs == {SOURCE: [SUMMARY]}
    assert interview.unreadable_sources == {}


def test_citations_stay_with_their_sentence(interview):
    units = split_sentences(interview.summary_text(SUMMARY))
    assert not any(u.startswith("[") for u in units)
    assert "The Applicant said the group later held the Applicant, who escaped. [AIR Question 50]" in units


def test_metadata_fields_are_not_claims(interview):
    claims = _sentences(interview.summary_text(SUMMARY))
    assert not any(c.startswith(("Source pdf:", "Interview id:", "Fullname:", "Uan:")) for c in claims)
    assert any(c.startswith("Summary: The Applicant said the claim is based on fear") for c in claims)
    assert is_metadata_field("Age: 28") and is_metadata_field("Interview date: 2026-04-14")
    assert not is_metadata_field("Medical conditions: The Applicant said there are none. [AIR Question 6]")


@pytest.mark.parametrize("source, summaries, expected", [
    ("summaryBuilderTranscriptValidationService", ["A long summary. " * 50], "only 1 word"),
    ("word " * 100, ["word " * 400], "its summary has 400"),
    (None, ["x"], "could not be read"),
])
def test_guard_spots_a_source_that_cannot_be_the_real_one(source, summaries, expected):
    problem = source_problem(source, summaries, "empty" if source is None else None)
    assert problem and expected in problem


def test_guard_passes_a_normal_source():
    assert source_problem("word " * 500, ["word " * 100]) is None


async def test_run_stops_before_scoring_when_every_source_is_unreadable(tmp_path):
    (tmp_path / "src").mkdir(), (tmp_path / "sum").mkdir()
    (tmp_path / "src" / "case.json").write_text(json.dumps({"source": "svc"}))
    (tmp_path / "sum" / "case_Run1_summary.txt").write_text("The Applicant said many things. " * 40)
    with pytest.raises(SystemExit, match="look unreadable"):
        await run_evaluation(
            RunSettings(source_dir=tmp_path / "src", summary_dir=tmp_path / "sum",
                        output_dir=tmp_path / "out", state_dir=tmp_path / "state"),
            AgentOptions(mode="local"))
    assert not (tmp_path / "state" / "lessons.jsonl").exists()  # no lessons from a bad input


def test_scoring_tool_refuses_an_unreadable_source(tmp_path):
    from rsi_eval.cases import find_cases

    (tmp_path / "src").mkdir(), (tmp_path / "sum").mkdir()
    (tmp_path / "src" / "case.txt").write_text("svc")
    (tmp_path / "sum" / "case_Run1_summary.txt").write_text("The Applicant said many things. " * 40)
    inv = build_inventory(tmp_path / "src", tmp_path / "sum")
    assert "only 1 word" in inv.unreadable_sources["case.txt"]
    assert "SOURCE LOOKS UNREADABLE" in find_cases(inv).cases[0].warnings[0]
    assert inv.excluding({"case.txt"}).summaries == []


def test_unresolved_problems_mark_verdicts_unreliable(sample_dirs):
    report = good_report()
    ev = report.evaluations[0]
    problem = f"{ev.source_file} / {ev.runs[0].summary_file}: 'consistency': no finding covers ..."
    assert unreliable_runs(report, [problem]) == {(ev.source_file, ev.runs[0].summary_file)}
    everything = {(e.source_file, r.summary_file) for e in report.evaluations for r in e.runs}
    assert unreliable_runs(report, ["self_critique is empty"]) == everything
    assert unreliable_runs(report, []) == set()

    ctx = EvalContext(inventory=build_inventory(*sample_dirs), unresolved=[problem])
    assert not ctx.trusted
    md = render_markdown(report, ctx)
    assert "Incomplete evaluation" in md and f"{ev.runs[0].verdict} (unreliable)" in md
    page = render_html(report, unresolved=[problem])
    assert "Incomplete evaluation" in page and 'class="badge unreliable"' in page
    assert "Unreliable" not in render_html(report, unresolved=[])


def test_unreadable_sources_are_listed_in_the_reports(sample_dirs):
    skipped = {"case.json": ("only 1 word(s) were extracted", ["case_Run1_summary.txt"])}
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), not_evaluated=skipped)
    assert "Not evaluated: the source looks unreadable" in render_markdown(good_report(), ctx)
    assert "case_Run1_summary.txt" in render_html(good_report(), not_evaluated=skipped)


def test_lessons_from_untrusted_runs_are_not_reused(tmp_path):
    entries = [
        {"lessons": ["Good lesson."], "trusted": True},
        {"lessons": ["Do not infer a missing transcript."], "trusted": False},
        {"lessons": ["Old lesson from a run that never passed."], "unresolved": ["a problem"]},
        {"lessons": ["Old lesson from a clean run."], "unresolved": []},
    ]
    (tmp_path / "lessons.jsonl").write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    assert recent_lessons(tmp_path) == ["Old lesson from a clean run.", "Good lesson."]
