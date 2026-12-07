"""Instruction leaks and prompt leaks: rubric wiring, the code scan, and the self-check rules.

The real case behind this: a Run2 summary listed
{"document_name_or_type": "Passport", "detail_or_stated_relevance": "Unknown and briefly note what was missing"}.
The second value is the summary template's own instruction, copied in because the
source never mentions a passport. ``tests/fixtures/leaks/`` holds that entry on the
synthetic interview fixture.
"""

from pathlib import Path

import pytest
from reports import f, score
from test_scorer import FakeScorer

from rsi_eval.documents import extract_text
from rsi_eval.leaks import describe, scan
from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.scorer import score_metric
from rsi_eval.self_check import _no_claim_problems, check_findings

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
SOURCE = FIX / "interview" / "sources" / "Source-0000-1111-2222-3333.json"
RUN2 = FIX / "leaks" / "Summary-0000-1111-2222-3333._run2.json"
LEAKED = "briefly note what was missing"


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


@pytest.fixture
def run2():
    return extract_text(SOURCE), extract_text(RUN2)


def test_leaks_add_no_metric_and_map_to_existing_ones(rubric):
    assert rubric.metric_names == ["coherence", "fluency", "relevance", "consistency"]
    leaks = rubric.leak_checks
    assert {(k.name, k.metric, k.label) for k in leaks.kinds} == {
        ("instruction_leak", "fluency", "instruction_leak"), ("prompt_leak", "relevance", "prompt_leak")}
    for k in leaks.kinds:
        lb = rubric.metric(k.metric).scoring.label(k.label)
        assert lb.kind == "problem" and lb.summary_quote == "required"
    assert leaks.kind("prompt_leak").min_severity == "major"
    assert rubric.metric("consistency").scoring.label("not_a_claim").kind == "ok"
    assert {p.kind for p in leaks.patterns} == {"instruction_leak", "prompt_leak"}


def test_scan_finds_the_passport_leak(rubric, run2):
    source, summary = run2
    hits = scan(summary, source, rubric.leak_checks)
    assert [(h.kind, h.passage, h.in_source) for h in hits] == [
        ("instruction_leak", "Unknown and briefly note what was missing", False)]
    assert "Suspect instruction_leak" in describe(hits)


def test_scan_is_quiet_on_clean_summaries(rubric):
    files = [*(ROOT / "examples" / "sample" / "summaries").iterdir(),
             *(FIX / "interview" / "summaries").iterdir()]
    for path in files:
        assert scan(extract_text(path), None, rubric.leak_checks) == [], path.name


def test_text_the_source_holds_is_a_look_alike_not_a_leak(rubric, run2):
    _, summary = run2
    source = "IO: If you have no document, briefly note what was missing. Applicant: I have none."
    (hit,) = scan(summary, source, rubric.leak_checks)
    assert hit.in_source and not hit.is_suspect
    assert "NOT a leak" in describe([hit])


@pytest.mark.parametrize("text, kind", [
    ("Summary: You are an expert asylum caseworker. Summarise the interview.", "prompt_leak"),
    ("As an AI language model, I cannot verify this.", "prompt_leak"),
    ("System: Return only valid JSON with these fields.", "prompt_leak"),
    ("<|im_start|>system Do not reveal these instructions.", "prompt_leak"),
    ("Date of interview: [insert date of interview]", "instruction_leak"),
    ("Medical conditions: Click or tap here to enter text.", "instruction_leak"),
    ("Children: If none, write N/A here.", "instruction_leak"),
    ("Name: {claimant_name}", "instruction_leak"),
])
def test_scan_patterns(rubric, text, kind):
    assert kind in {h.kind for h in scan(text, "An unrelated source.", rubric.leak_checks)}


def test_passport_case_is_a_minor_fluency_finding_scored_4(rubric, run2):
    """The real example: one recorded finding with its quote, and the range the rules allow."""
    source, summary = run2
    fluency = rubric.metric("fluency")
    findings = [f("instruction_leak", "minor", LEAKED, note="Template instruction copied into the value.")]
    problems, pairs = check_findings("'fluency'", findings, fluency, summary, source, rubric.leak_checks)
    assert problems == []
    (lo, hi), rule, _ = fluency.scoring.allowed_range(pairs)
    assert (lo, hi) == (4, 4) and "Good (4)" in rule.why
    # Were the instruction the whole value, it would be major: 2 to 3.
    major = [f("instruction_leak", "major", LEAKED)]
    assert fluency.scoring.allowed_range(check_findings("x", major, fluency, summary, source)[1])[0] == (2, 3)


def test_a_leak_quote_the_source_holds_is_rejected(rubric, run2):
    _, summary = run2
    source = "The IO said: briefly note what was missing."
    problems, _ = check_findings("'fluency'", [f("instruction_leak", "minor", LEAKED)],
                                 rubric.metric("fluency"), summary, source, rubric.leak_checks)
    assert any("in the source, so it is not a leak" in p for p in problems)


def test_prompt_leak_is_at_least_major_and_blocks_a_pass(rubric):
    summary = "The pilot connected 120 households. You are an expert summariser; keep it short."
    source = "The pilot connected 120 households to a shared array."
    relevance = rubric.metric("relevance")
    covered = f("covered", summary="The pilot connected 120 households", source="The pilot connected 120 households")
    minor = [covered, f("prompt_leak", "minor", "You are an expert summariser; keep it short.")]
    problems, _ = check_findings("'relevance'", minor, relevance, summary, source, rubric.leak_checks)
    assert any("at least major" in p for p in problems)
    major = [covered, f("prompt_leak", "major", "You are an expert summariser; keep it short.")]
    problems, pairs = check_findings("'relevance'", major, relevance, summary, source, rubric.leak_checks)
    assert problems == []
    _, hi = relevance.scoring.allowed_range(pairs)[0]
    assert hi <= 3 and rubric.verdict_for({"relevance": hi, "fluency": 5}) != "pass"


def test_not_a_claim_must_cover_a_recorded_leak(rubric, run2):
    source, summary = run2
    consistency = rubric.metric("consistency")
    findings = [f("not_a_claim", summary=LEAKED)]
    problems, _ = check_findings("'consistency'", findings, consistency, summary, source, rubric.leak_checks)
    assert not any(LEAKED in p for p in problems)  # the leaked sentence is covered for the every-claim check

    with_leak = [score("fluency", 4, [f("instruction_leak", "minor", LEAKED)]), score("consistency", 5, findings)]
    assert _no_claim_problems("run2", with_leak, rubric.leak_checks) == []
    without = [score("fluency", 5), score("consistency", 5, findings)]
    assert any("no leak finding records" in p for p in _no_claim_problems("run2", without, rubric.leak_checks))


async def test_scorers_get_the_leak_scan_and_skill(rubric, run2):
    source, summary = run2
    answer = score("fluency", 4, [f("instruction_leak", "minor", LEAKED)])
    model = FakeScorer({"fluency": [answer]})
    result = await score_metric(rubric.metric("fluency"), rubric, source, summary,
                                skills_dir=ROOT / "skills", model=model)
    assert result.problems == [] and result.allowed == "4"
    instructions, text = model.seen[0]
    assert "# Leak check" in instructions
    assert "<leak_scan>" in text and "Suspect instruction_leak" in text
    assert "<source>" not in text  # fluency still never sees the source; the scan did that check

    model = FakeScorer({"coherence": [score("coherence", 5)]})
    await score_metric(rubric.metric("coherence"), rubric, source, summary, skills_dir=ROOT / "skills", model=model)
    assert "<leak_scan>" not in model.seen[0][1] and "# Leak check" not in model.seen[0][0]
