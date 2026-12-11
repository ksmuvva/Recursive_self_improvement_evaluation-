"""At the start of a run the user says which tools the agent may use: 0 = all, 1 = choose from a list.

Only the chosen tools, and the tools they need, are given to the agent. A report is written
whatever was chosen, and it says which tools were not chosen.
"""

from conftest import docx_text
import io
import json
from pathlib import Path

import pytest
from reports import good_report
from test_agent_run import (
    FAITHFULNESS_CALLS,
    ScriptedModel,
    _FakeEmbedder,
    _FakeFaithJudge,
    _FakeJudge,
    submit,
    use_model,
)

from rsi_eval.agent import AgentOptions
from rsi_eval.cli import _parser, tools_for_this_run
from rsi_eval.discovery import load_tools
from rsi_eval.instructions import build_instructions
from rsi_eval.inventory import build_inventory
from rsi_eval.render import render_markdown
from rsi_eval.runner import RunSettings, run_evaluation
from rsi_eval.self_check import EvalContext, validate
from rsi_eval.tool_choice import ask, choosable, choose, from_text, parse_numbers

TOOLS = Path(__file__).resolve().parents[1] / "tools"
ALL_NINE = ["citation_consistency", "citation_precision", "find_evaluation_cases", "score_summary",
            "open_evaluation_case", "allowed_score_range", "write_html_report", "note", "semantic_judgment",
            "source_faithfulness"]
THE_FOUR = ["score_summary", "citation_precision", "citation_consistency", "semantic_judgment", "source_faithfulness"]


# --- which tools can be chosen, and what each one needs --------------------------------------


def test_the_list_is_the_main_tools_not_their_helpers():
    assert [t.name for t in load_tools(TOOLS)] == ALL_NINE
    assert choosable(ALL_NINE) == THE_FOUR
    # A tool added to tools/ later can be chosen too, after the four.
    assert choosable(ALL_NINE + ["my_new_check"]) == THE_FOUR + ["my_new_check"]
    assert choosable(["note", "find_evaluation_cases"]) == []


def test_all_tools_means_nothing_is_taken_away():
    choice = choose(ALL_NINE, None)
    assert choice.chosen == tuple(THE_FOUR) and choice.not_chosen == () and choice.skip == frozenset()
    assert choice.scoring


def test_a_chosen_tool_brings_the_tools_it_needs_and_nothing_else():
    choice = choose(ALL_NINE, ["semantic_judgment"])
    assert choice.chosen == ("semantic_judgment",)
    assert choice.not_chosen == ("score_summary", "citation_precision", "citation_consistency", "source_faithfulness")
    # Scoring is off, so the three helpers only scoring needs go with it. Finding the files and
    # note-taking stay: every tool needs them.
    assert choice.skip == {"score_summary", "open_evaluation_case", "allowed_score_range", "write_html_report",
                           "citation_precision", "citation_consistency", "source_faithfulness"}
    assert not choice.scoring

    choice = choose(ALL_NINE, ["citation_precision", "score_summary"])
    assert choice.chosen == ("score_summary", "citation_precision")  # in the list's order, whatever was typed
    assert choice.skip == {"citation_consistency", "semantic_judgment", "source_faithfulness"}  # helpers stay
    assert choice.scoring


# --- reading what the user typed -------------------------------------------------------------


@pytest.mark.parametrize("typed, numbers", [
    ("1 2 3 4", [1, 2, 3, 4]), ("1/2", [1, 2]), ("4", [4]), ("1,3", [1, 3]), (" 2 , 4 ", [2, 4]),
    ("1234", [1, 2, 3, 4]),  # typed without spaces
    ("3 1 3", [3, 1]),  # a number given twice counts once
])
def test_numbers_can_be_typed_with_spaces_commas_or_slashes(typed, numbers):
    assert parse_numbers(typed, 4) == numbers


@pytest.mark.parametrize("typed", ["", "0", "5", "1 9", "one", "1.5", "-1"])
def test_anything_else_is_not_an_answer(typed):
    assert parse_numbers(typed, 4) is None


def test_with_ten_or_more_tools_a_two_digit_number_is_one_tool():
    assert parse_numbers("12", 12) == [12]
    assert parse_numbers("12", 4) == [1, 2]


def _ask(*typed):
    answers, said = list(typed), []

    def read(prompt):
        said.append(prompt)
        if not answers:
            raise EOFError
        return answers.pop(0)

    tools = [(name, f"what {name} does") for name in THE_FOUR]
    return ask(tools, read=read, say=said.append), "\n".join(said)


def test_zero_runs_all_tools_without_showing_the_list():
    chosen, said = _ask("0")
    assert chosen is None and "0 = all tools" in said and "1 = choose tools" in said
    assert "score_summary" not in said


def test_one_shows_the_numbered_list_and_reads_the_numbers():
    chosen, said = _ask("1", "2/4")
    assert chosen == ["citation_precision", "semantic_judgment"]
    assert "  1. score_summary: what score_summary does" in said
    assert "  4. semantic_judgment: what semantic_judgment does" in said


def test_a_wrong_answer_is_asked_again():
    chosen, said = _ask("yes", "1", "7", "", "3")
    assert chosen == ["citation_consistency"]
    assert "Type 0 or 1." in said and said.count("Type one or more numbers from 1 to 5") == 2


def test_no_one_at_the_keyboard_means_all_tools():
    assert _ask()[0] is None  # the question could not be read at all
    assert _ask("1")[0] is None  # nor the numbers


def test_the_choice_can_be_given_on_the_command_line():
    assert from_text("all", THE_FOUR) is None
    assert from_text("2,4", THE_FOUR) == ["citation_precision", "semantic_judgment"]
    assert from_text("semantic_judgment, score_summary", THE_FOUR) == ["semantic_judgment", "score_summary"]
    with pytest.raises(ValueError, match="1 to 5"):
        from_text("9", THE_FOUR)
    with pytest.raises(ValueError, match="no_such_tool"):
        from_text("no_such_tool", THE_FOUR)


# --- the command line: when to ask ------------------------------------------------------------


def _tools():
    return load_tools(TOOLS)


def test_the_command_line_asks_only_when_someone_can_answer(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "0")
    args = _parser().parse_args(["--source", "a", "--summaries", "b"])

    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # not a terminal: a script, a scheduled run
    choice = tools_for_this_run(args, _tools())
    assert asked == [] and choice.not_chosen == ()

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.setattr("sys.stdin", Terminal(""))
    choice = tools_for_this_run(args, _tools())
    assert len(asked) == 1 and choice.not_chosen == ()


def test_run_tools_on_the_command_line_skips_the_question(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("must not ask"))
    args = _parser().parse_args(["--source", "a", "--summaries", "b", "--run-tools", "2,4"])
    choice = tools_for_this_run(args, _tools())
    assert choice.chosen == ("citation_precision", "semantic_judgment")
    said = capsys.readouterr().out
    assert "Tools for this run: citation_precision, semantic_judgment" in said
    assert "Not chosen: score_summary, citation_consistency" in said
    with pytest.raises(SystemExit, match="1 to 5"):
        tools_for_this_run(_parser().parse_args(["--source", "a", "--summaries", "b", "--run-tools", "8"]), _tools())


# --- what the agent is told, and what the self-check accepts ---------------------------------


def unscored(report=None):
    """The report of a run with summary scoring switched off: every file listed, nothing scored."""
    report = report or good_report()
    for ev in report.evaluations:
        ev.comparisons, ev.trend = [], None
        for run in ev.runs:
            run.scores, run.verdict, run.issues = [], "not_scored", []
    return report


def test_the_agent_is_told_which_tools_are_off():
    assert "Tools for this run" not in build_instructions(False)
    told = build_instructions(False, not_chosen=("citation_consistency",))
    assert "## Tools for this run" in told and "`citation_consistency`" in told
    assert "not_scored" not in told  # scoring is on: it scores as usual
    told = build_instructions(False, not_chosen=("score_summary", "citation_precision"))
    assert '`verdict: "not_scored"`' in told and "`scores: []`" in told
    assert "## Scoring rubric" not in told  # nothing to score with


def test_without_scoring_the_self_check_wants_every_file_listed_and_nothing_scored(sample_dirs):
    inv = build_inventory(*sample_dirs)
    ctx = EvalContext(inventory=inv, scoring_required=False)
    assert validate(unscored(), ctx) == []
    # A scored report is sent back: the user did not ask for scores in this run.
    problems = validate(good_report(), ctx)
    assert problems and all("summary scoring is switched off" in p for p in problems)
    # The other way round: with scoring on, "not_scored" is not a verdict.
    problems = validate(unscored(), EvalContext(inventory=inv))
    assert any('"not_scored"' in p for p in problems)
    # A file left out is still caught.
    report = unscored()
    report.evaluations.pop()
    assert any("neither evaluated nor listed" in p for p in validate(report, ctx))


def test_without_scoring_a_chosen_tool_must_still_be_run(sample_dirs):
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), scoring_required=False, semantic_required=True)
    assert any("Run semantic_judgment" in p for p in validate(unscored(), ctx))


# --- end to end: the agent gets only the chosen tools, and a report is written ----------------


async def _run(sample_dirs, tmp_path, monkeypatch, calls, chosen):
    model = ScriptedModel(calls)
    use_model(monkeypatch, model)
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIEmbedder", _FakeEmbedder)  # no network in tests
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIJudge", _FakeJudge)
    monkeypatch.setattr("rsi_eval.faithfulness.OpenAIFaithJudge", _FakeFaithJudge)
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "fake-embedding")
    choice = choose([t.name for t in load_tools(TOOLS)], chosen)
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=TOOLS, skills_dir=tmp_path / "no_skills", memory=False, mode="local",
                     skip_tools=choice.skip, not_chosen=choice.not_chosen))
    return model, outcome


async def test_only_semantic_judgment_chosen_gives_a_report_for_it(sample_dirs, tmp_path, monkeypatch):
    model, outcome = await _run(sample_dirs, tmp_path, monkeypatch, [
        ("semantic_judgment", {"source_file": "solar_report.md"}), submit(unscored())], ["semantic_judgment"])
    # The agent had the chosen tool and what every run needs; the other tools were not there to call.
    assert {"semantic_judgment", "find_evaluation_cases", "note", "submit_evaluation"} <= set(model.seen_tools)
    assert not {"score_summary", "open_evaluation_case", "allowed_score_range", "write_html_report",
                "citation_precision", "citation_consistency"} & set(model.seen_tools)
    assert "## Tools for this run" in model.instructions
    # The report was accepted at once and written, with the chosen tool's result in it.
    assert outcome.attempts == 1 and not outcome.unresolved
    payload = json.loads(outcome.report_json.read_text())
    assert payload["status"] == "complete"
    assert payload["tools"] == {"chosen": ["semantic_judgment"],
                                "not_chosen": ["score_summary", "citation_precision", "citation_consistency",
                                               "source_faithfulness"]}
    assert payload["semantic_judgment"][0]["pairs"][0]["score"] == 1.0
    assert payload["citation_precision"] == [] and payload["citation_consistency"] == []
    md = outcome.report_md.read_text()
    assert "**Tools chosen for this run:** semantic_judgment" in md
    assert "**Not chosen, so not run:** score_summary, citation_precision, citation_consistency" in md
    assert "## Semantic judgment across runs" in md and "| **1.00** |" in md
    assert "Summary scoring was not chosen for this run" in md
    page = docx_text(outcome.report_html)
    assert "Tools chosen for this run" in page and "Summary scoring was not chosen for this run" in page
    assert "Overall semantic similarity" in page


async def test_a_tool_that_was_not_chosen_is_not_asked_for(sample_dirs, tmp_path, monkeypatch):
    # Only citation precision: the self-check must not send the report back for semantic judgment
    # or citation consistency. (The sample summaries have no citations, so there is nothing to check.)
    _, outcome = await _run(sample_dirs, tmp_path, monkeypatch, [submit(unscored())], ["citation_precision"])
    assert outcome.attempts == 1 and not outcome.unresolved
    md = outcome.report_md.read_text()
    assert "**Not chosen, so not run:** score_summary, citation_consistency, semantic_judgment" in md
    assert "## Semantic judgment across runs" not in md  # not "Not run: no embedding model": it was not chosen


async def test_all_tools_is_the_run_as_it_always_was(sample_dirs, tmp_path, monkeypatch):
    model, outcome = await _run(sample_dirs, tmp_path, monkeypatch, [
        ("semantic_judgment", {"source_file": "solar_report.md"}), *FAITHFULNESS_CALLS, submit(good_report())], None)
    assert set(ALL_NINE) <= set(model.seen_tools) and "Tools for this run" not in model.instructions
    payload = json.loads(outcome.report_json.read_text())
    assert payload["tools"]["not_chosen"] == [] and payload["tools"]["chosen"] == THE_FOUR
    assert "Not chosen" not in outcome.report_md.read_text()


def test_the_report_says_what_was_not_chosen(sample_dirs):
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), scoring_required=False,
                      chosen=("semantic_judgment",), not_chosen=("score_summary",))
    md = render_markdown(unscored(), ctx)
    assert "**Tools chosen for this run:** semantic_judgment" in md
    assert "| solar_report.md | solar_report_Run1_summary.txt | 1 | not scored |" in md
