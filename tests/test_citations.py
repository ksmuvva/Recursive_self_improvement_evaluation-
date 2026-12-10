"""Tool two: citation precision. Code finds and fetches citations; a model judges them."""

import json
from pathlib import Path

import pytest
from agents.tool_context import ToolContext
from reports import good_report

from rsi_eval.citation_judge import OpenAICitationJudge
from rsi_eval.citations import (
    DEFAULT_CITATION_CONFIG,
    CitationConfig,
    CitationJudgement,
    best_candidates,
    check_citations,
    expand_citation,
    find_claims,
    load_citation_config,
    source_parts,
)
from rsi_eval.discovery import load_tools
from rsi_eval.inventory import build_inventory
from rsi_eval.render import render_markdown
from rsi_eval.render_html import render_html
from rsi_eval.self_check import EvalContext, validate

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "interview"
SOURCE = "Source-0000-1111-2222-3333.json"
SUMMARY = "Summary-0000-1111-2222-3333._run1.json"


@pytest.fixture
def cfg():
    return load_citation_config(ROOT / DEFAULT_CITATION_CONFIG)


@pytest.fixture
def inv():
    return build_inventory(FIXTURE / "sources", FIXTURE / "summaries")


class FakeJudge:
    """Answers by claim text; records what it was shown."""

    def __init__(self, answers):
        self.answers, self.seen = answers, []

    async def judge(self, claim, cited, candidates):
        self.seen.append((claim.id, sorted(cited), sorted(candidates)))
        for key, answer in self.answers.items():
            if key in claim.text:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return CitationJudgement(verdict="accurate", supporting_refs=sorted(cited), unsupporting_refs=[],
                                 should_cite=[], reasoning="Each cited answer says it.", observation="")


# --- code: find, expand and fetch ------------------------------------------------------


@pytest.mark.parametrize("body, refs, problem", [
    ("Question 36-40, 59-63", [f"Q{n}" for n in (*range(36, 41), *range(59, 64))], None),
    ("Question 40- 44", [f"Q{n}" for n in range(40, 45)], None),
    ("Question 6", ["Q6"], None),
    ("Claimant ID", ["Claimant ID"], None),
    ("Question 1-125", [], "too many"),
    ("Question 44-40", [], "not a valid list"),
    ("Page 3", [], "does not match any citation format"),
])
def test_citations_expand_into_source_references(cfg, body, refs, problem):
    got, problems = expand_citation(body, cfg)
    assert got == refs
    assert (problem is None and not problems) or (problem and problem in problems[0])


def test_claims_carry_their_citations_and_context(cfg, inv):
    claims, uncited = find_claims(inv.summary_text(SUMMARY), cfg)
    assert {"[AIR Question 36-37]", "[AIR Question 41-43]", "[AIR Claimant ID]"} <= {c.citations[0] for c in claims}
    first = next(c for c in claims if c.citations == ["[AIR Question 36-37]"])
    assert first.text == "The Applicant said the claim is based on fear of Adamu and his group."  # label removed
    assert first.refs == ["Q36", "Q37"]
    review = next(c for c in claims if c.text == "This may warrant review.")
    assert "three months" in review.context  # a claim that refers back gets the sentence before it
    assert uncited == []


def test_source_parts_are_found_by_heading(cfg, inv):
    parts = source_parts(inv.source_text(SOURCE), cfg)
    assert parts["Q36"].startswith("## Interview questions 36\nQuestion: Who do you fear")
    assert "Application registration card" in parts["Claimant ID"]
    assert "Q99" not in parts


def test_candidates_point_to_where_the_claim_really_is(cfg, inv):
    parts = source_parts(inv.source_text(SOURCE), cfg)
    claims, _ = find_claims("The Applicant said he stayed in another town for three months. [AIR Question 36]",
                            cfg)
    assert best_candidates(claims[0], parts, 2)[0][0] == "Q53"


def test_another_citation_style_needs_only_a_config(tmp_path):
    cfg = CitationConfig.from_dict({
        "name": "page citations", "citation_pattern": r"\(p\.\s*(?P<body>[^)]+)\)",
        "references": [{"name": "page", "pattern": r"(?P<numbers>[\d,\s-]+)", "label": "p{n}",
                        "source_heading": r"^Page (?P<n>\d+)$"}],
    })
    claims, _ = find_claims("Revenue rose. (p. 2-3)", cfg)
    assert claims[0].refs == ["p2", "p3"]
    assert set(source_parts("Page 1\nIntro.\nPage 2\nRevenue rose.\nPage 3\nCosts fell.", cfg)) == {"p1", "p2", "p3"}


# --- code and model together ----------------------------------------------------------


async def test_precision_counts_supporting_parts(cfg, inv):
    judge = FakeJudge({
        "kills people": CitationJudgement(
            verdict="partly_accurate", supporting_refs=["Q37"], unsupporting_refs=["Q53"], should_cite=[],
            reasoning="Q37 says it; Q53 is about the other town.", observation="Q53 does not say this."),
        "killed the Applicant's father": CitationJudgement(
            verdict="accurate", supporting_refs=["Q41", "Q43"], unsupporting_refs=[], should_cite=[],
            reasoning="Q41 and Q43 say it; Q42 is not in the source.", observation=""),
    })
    r = await check_citations(SOURCE, SUMMARY, inv.source_text(SOURCE), inv.summary_text(SUMMARY), cfg, judge)
    by_text = {c.sentence: c for c in r.claims}

    wide = next(c for s, c in by_text.items() if "kills people" in s)
    assert wide.verdict == "partly_accurate" and wide.unsupporting_refs == ["Q53"]

    # Q42 is not in the source: code flags it, and "accurate" with a failed reference is downgraded.
    father = next(c for s, c in by_text.items() if "father" in s)
    assert father.missing_refs == ["Q42"] and father.verdict == "partly_accurate"
    assert "Q42, which the source does not have" in father.observation

    # A citation to nothing in the source is unsupported without asking the model.
    ghost = next(c for s, c in by_text.items() if "[AIR Question 99]" in s)
    assert ghost.verdict == "unsupported" and ghost.missing_refs == ["Q99"]
    assert all("killed on return" not in claim for claim, *_ in judge.seen)

    assert r.cited_refs == 2 + 3 + 1 + 1 + 1 + 2 + 1 + 1  # every cited part, ranges expanded
    assert r.supporting_refs == r.cited_refs - 3  # Q42, Q53 and Q99 do not support their sentence
    assert r.precision == round(r.supporting_refs / r.cited_refs, 3)
    assert r.by_verdict["unsupported"] == 1 and r.claim_accuracy == round(r.accurate_claims / r.cited_claims, 3)


async def test_a_failed_model_call_is_reported_not_lost(cfg, inv):
    judge = FakeJudge({"based on fear": RuntimeError("rate limited")})
    r = await check_citations(SOURCE, SUMMARY, inv.source_text(SOURCE), inv.summary_text(SUMMARY), cfg, judge)
    failed = next(c for c in r.claims if "based on fear" in c.sentence)
    assert failed.verdict == "not_judged" and "rate limited" in r.errors[0]
    assert r.by_verdict["not_judged"] == 1 and len(r.claims) > 1


class FakeClient:
    """Stands in for AsyncOpenAI: answers every Responses API call with ``answer`` and keeps the requests."""

    def __init__(self, answer: dict):
        self.requests: list[dict] = []
        outer = self

        class _Responses:
            async def create(self, **kw):
                outer.requests.append(kw)
                return type("Response", (), {"output_text": json.dumps(answer)})()

        self.responses = _Responses()


async def test_the_model_judge_runs_through_check_citations(cfg):
    answer = {"reasoning": "The claim names Adamu; Q36 answers 'Adamu'.", "verdict": "accurate",
              "supporting_refs": ["Q36"], "unsupporting_refs": [], "should_cite": [], "observation": ""}
    client = FakeClient(answer)
    judge = OpenAICitationJudge("gpt-test", client=client)
    source = "## Interview questions 36\nQuestion: Who do you fear?\nAnswer: Adamu\n" + "Padding words. " * 20
    r = await check_citations("s", "t", source, "The Applicant fears Adamu. [AIR Question 36]", cfg, judge)
    assert r.precision == 1.0 and r.claims[0].reasoning.startswith("The claim names Adamu")
    request = client.requests[-1]
    assert "Answer: Adamu" in request["input"] and "partly_accurate" in request["input"]  # cited part, verdict rules
    schema = request["text"]["format"]
    assert schema["strict"] and schema["schema"]["properties"]["verdict"]["enum"] == [
        "accurate", "partly_accurate", "inaccurate", "unsupported"]
    assert list(schema["schema"]["properties"])[0] == "reasoning"  # reasoning is written before the verdict


async def test_the_model_judge_asks_for_high_reasoning_by_default(cfg):
    client = FakeClient({"reasoning": "", "verdict": "accurate", "supporting_refs": [], "unsupporting_refs": [],
                         "should_cite": [], "observation": ""})
    judge = OpenAICitationJudge("gpt-5.1", client=client)
    source = "## Interview questions 36\nQuestion: Who do you fear?\nAnswer: Adamu\n" + "Padding words. " * 20
    await check_citations("s", "t", source, "The Applicant fears Adamu. [AIR Question 36]", cfg, judge)
    assert client.requests[-1]["model"] == "gpt-5.1"
    assert client.requests[-1]["reasoning"] == {"effort": "high"}


# --- the tool, the self-check and the reports -------------------------------------------


def _ctx(inv, cfg, judge=None):
    return EvalContext(inventory=inv, citation_config=cfg, citation_judge=judge or FakeJudge({}),
                       citations_required=True)


async def _call(ctx, **args):
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "citation_precision")
    raw = json.dumps(args)
    return await tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=raw), raw)


async def test_tool_checks_a_summary_and_keeps_the_result(cfg, inv):
    ctx = _ctx(inv, cfg)
    out = json.loads(await _call(ctx, source_file=SOURCE, summary_file=SUMMARY))
    assert out["citation_precision"] is not None and out["citations"] == 8
    assert any(o["missing_refs"] == ["Q99"] for o in out["observations"])
    assert (SOURCE, SUMMARY) in ctx.citation_results


async def test_tool_explains_when_it_cannot_check(cfg, inv):
    assert "No citation config" in await _call(_ctx(inv, None), source_file=SOURCE, summary_file=SUMMARY)
    assert "Unknown or unreadable source" in await _call(_ctx(inv, cfg), source_file="x", summary_file=SUMMARY)


def test_self_check_asks_for_unchecked_citations(sample_dirs, cfg):
    sources, summaries = sample_dirs
    ctx = EvalContext(inventory=build_inventory(sources, summaries), citation_config=cfg, citations_required=True)
    report = good_report()
    path = report.evaluations[0].runs[0].summary_file
    ctx.inventory.summaries[[s.rel for s in ctx.inventory.summaries].index(path)].text += " [AIR Question 1]"
    assert any("Run citation_precision" in p for p in validate(report, ctx))


async def test_reports_show_citation_precision(sample_dirs, cfg, inv):
    ctx = _ctx(inv, cfg)
    await _call(ctx, source_file=SOURCE, summary_file=SUMMARY)
    result = ctx.citation_results[(SOURCE, SUMMARY)]
    md_ctx = EvalContext(inventory=build_inventory(*sample_dirs), citation_results=ctx.citation_results)
    md = render_markdown(good_report(), md_ctx)
    assert "## Citation precision" in md and f"{result.precision:.0%}" in md and "[AIR Question 99]" in md
    page = render_html(good_report(), citations=[result])
    assert "<h2>Citation precision</h2>" in page and "Unsupported" in page
