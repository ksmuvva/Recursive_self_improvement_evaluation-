"""Tool one: identifying cases and measuring them, exactly and repeatably."""

import json
from pathlib import Path

import pytest
from reports import f

from rsi_eval.cases import (
    content_tokens, coverage, find_cases, numbers, open_case, split_sentences,
)
from rsi_eval.inventory import build_inventory
from rsi_eval.discovery import load_tools

ROOT = Path(__file__).resolve().parents[1]


def write(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text)
    return folder


SOLAR = ("The pilot connected 120 households to a 400 kW array. It produced 520 MWh, "
         "8 percent below forecast. Households saved 14 percent on their bills.")
LEAVE = ("Employees get 26 weeks of paid parental leave. A further 13 weeks may be taken unpaid. "
         "Eight weeks' notice is required.")


# --- the measuring helpers -------------------------------------------------------------

def test_numbers_are_normalised():
    assert numbers("1,200 homes, 8 percent, 3.5% and eight weeks") == ["1200", "8%", "3.5%", "8"]
    assert numbers("Run one only") == []  # "one" is not counted as a quantity


def test_sentences_handle_lists_and_headings():
    text = "# Title\n\n- First point here.\n- Second point. Third sentence.\n1. Numbered item"
    assert split_sentences(text) == ["Title", "First point here.", "Second point.", "Third sentence.",
                                     "Numbered item"]


def test_content_words_ignore_stop_words_and_number_words():
    assert content_tokens("The households saved eight percent") == {"household", "sav", "8", "percent"}
    assert coverage({"a", "b"}, {"a"}) == 0.5


# --- tool 1a: identifying the cases ----------------------------------------------------

def test_sample_cases(sample_dirs):
    result = find_cases(build_inventory(*sample_dirs))
    by_source = {c.source_file: c for c in result.cases}
    solar = by_source["solar_report.md"]
    assert [r.run for r in solar.runs] == [1, 2]
    assert all(r.content_fit > 0.7 for r in solar.runs)
    assert solar.warnings == [] and result.unmatched_summaries == []


def test_odd_inputs_are_flagged(tmp_path):
    src = write(tmp_path / "src", {"solar.txt": SOLAR, "leave.txt": LEAVE, "orphan.txt": "Nothing else."})
    summ = write(tmp_path / "sum", {
        "solar_Run1_summary.txt": "120 households joined; output was 8 percent below forecast.",
        "solar_Run1_summary_copy.txt": "120 households joined a 400 kW array.",
        "solar_Run3_summary.txt": LEAVE,  # content belongs to the leave policy
        "parental_Run1_summary.txt": "Employees get 26 weeks of paid leave and 13 unpaid weeks.",
        "unknown_notes.txt": "Completely unrelated text about football.",
        "slides.pptx": "binary",
    })
    result = find_cases(build_inventory(src, summ))
    solar = next(c for c in result.cases if c.source_file == "solar.txt")
    text = " ".join(solar.warnings)
    assert "used more than once: 1" in text
    assert "missing in the sequence: 2" in text
    assert "fits 'leave.txt' better" in text
    orphan = next(c for c in result.cases if c.source_file == "orphan.txt")
    assert "No summary is paired" in orphan.warnings[0]
    unmatched = {u["summary_file"]: u for u in result.unmatched_summaries}
    assert unmatched["parental_Run1_summary.txt"]["suggested_source"] == "leave.txt"
    assert unmatched["unknown_notes.txt"]["suggested_source"] is None
    assert result.skipped_files == ["summaries/slides.pptx"]


# --- tool 1b: opening a case -----------------------------------------------------------

def test_open_case_aligns_flags_and_diffs():
    run1 = "The pilot connected 120 households. Output was 8 percent below forecast."
    run2 = "The pilot connected 120 households. Output was 15 percent above forecast. A new battery was installed."
    view = open_case(SOLAR, {"r1": run1, "r2": run2})
    a1, a2 = view.summaries["r1"]
    assert a1.sentence_id == "A1" and a1.best_source[0][0] == "S1"
    assert a2.numbers_not_in_source == []
    b2, b3 = view.summaries["r2"][1:]
    assert b2.numbers_not_in_source == ["15%"]
    assert b3.low_support
    diff = view.run_diffs[0]
    assert ("A1", "B1", 1.0) in diff.matched and "B3" in diff.only_in_b
    assert diff.numbers_only_in_a == ["8"] and diff.numbers_only_in_b == ["15"]


def test_same_input_same_output():
    view1 = open_case(SOLAR, {"a": "The pilot connected 120 households.", "b": "Households saved 14 percent."})
    view2 = open_case(SOLAR, {"a": "The pilot connected 120 households.", "b": "Households saved 14 percent."})
    assert view1 == view2


# --- the tools as the agent sees them --------------------------------------------------

def test_tool_one_is_discovered():
    names = [t.name for t in load_tools(ROOT / "tools")]
    i = names.index("find_evaluation_cases")
    assert names[i:i + 4] == ["find_evaluation_cases", "score_summary", "open_evaluation_case", "allowed_score_range"]


@pytest.mark.parametrize("name", ["find_evaluation_cases", "score_summary", "open_evaluation_case", "allowed_score_range"])
def test_tool_schemas_are_strict(name):
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == name)
    assert tool.strict_json_schema
    assert tool.params_json_schema.get("additionalProperties") is False


def test_sentences_split_at_labelled_fields_and_citations():
    from rsi_eval.cases import split_sentences

    text = ("# Basis of claim\nSummary: The claim is based on fear of Adamu. [AIR Question 36-40] "
            "The family land was disputed. [AIR Question 41]\nFear of harm: Being killed on return.\n"
            "A hard-wrapped line\nstays one sentence.")
    assert split_sentences(text) == [
        "Basis of claim",
        "Summary: The claim is based on fear of Adamu. [AIR Question 36-40]",
        "The family land was disputed. [AIR Question 41]",
        "Fear of harm: Being killed on return.",
        "A hard-wrapped line stays one sentence.",
    ]


def test_sentences_split_after_a_closing_quote():
    from rsi_eval.cases import split_sentences

    # Citations already stripped (as semantic judgment does): the stop sits inside the quote.
    text = ("The Applicant said “they held me and I ran away.” The wording is unclear. "
            "He said \"It is not Nathan Silva.\" The accounts differ. (See the notes.) Next point.")
    assert split_sentences(text) == [
        "The Applicant said “they held me and I ran away.”",
        "The wording is unclear.",
        "He said \"It is not Nathan Silva.\"",
        "The accounts differ.",
        "(See the notes.)",
        "Next point.",
    ]
