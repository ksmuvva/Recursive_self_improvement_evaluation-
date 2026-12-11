"""Tool five: source faithfulness. Each summary sentence against the source: retrieval by embeddings,
verdict (supported / partial / contradicted / not_found) by the chat model."""

from conftest import docx_text
import json
from pathlib import Path

from agents.tool_context import ToolContext

from rsi_eval.discovery import load_tools
from rsi_eval.faithfulness import (
    SOURCE_SKIP,
    source_units,
    check_summary,
    is_template_line,
    match_strength,
    markdown_section,
    render_page,
    sme_scale,
    source_sentences,
    with_context,
)
from rsi_eval.inventory import build_inventory
from rsi_eval.self_check import EvalContext

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "interview"
SOURCE = "Source-0000-1111-2222-3333.json"

SOURCE_TEXT = ("The applicant moved to Leeds in 2019 and works as a nurse. "
               "She has two children at the local school. "
               "Her rent is paid monthly to a housing association.")


class KeywordEmbedder:
    """A vector per keyword, so retrieval is known in advance."""

    model = "fake-embedding"
    KEYS = ("Leeds", "children", "rent")

    async def embed(self, texts):
        return [[1.0 if k in t else 0.01 for k in self.KEYS] for t in texts]


class ScriptedJudge:
    model = "fake-chat"

    def __init__(self, verdicts=None, error=None):
        self.verdicts, self.error, self.calls = verdicts or {}, error, []

    async def judge(self, sentences, retrieved, passages):
        self.calls.append((sentences, retrieved, passages))
        if self.error:
            raise self.error
        return self.verdicts, []


def test_source_is_embedded_by_sentence_and_shown_with_its_neighbours():
    units = source_sentences(SOURCE_TEXT)
    assert units == ["The applicant moved to Leeds in 2019 and works as a nurse.",
                     "She has two children at the local school.",
                     "Her rent is paid monthly to a housing association."]
    shown = with_context(units)
    assert shown[1] == " ".join(units[:2])  # no sentence before the first
    assert shown[2] == " ".join(units)  # "She" comes with the sentence that says who she is
    assert with_context(units, context=0)[2] == units[1]


def test_record_keeping_lines_are_not_embedded():
    text = ("SYNTHETIC TEST DATA - Not a live case record\nInterview id: Synth2026\nInterview date: 2026-01-01\n"
            "Uan: 0000-1111\nUnique application number: 0000-1111\nInterview questions 36\n"
            "Record scope: This PDF includes separate administrative details, interview questions and answers, "
            "concluding information, outstanding evidence, comments and source metadata. Empty source fields are "
            "explicitly shown as Not recorded.\nOutstanding evidence: Not recorded\n"
            "Question: Who do you fear?\nAnswer: I fear Adamu.\nLanguage: HAUSA")
    banners = ("synthetic test data", "not a live case record")  # from the rubric's source_banners
    assert source_sentences(text, SOURCE_SKIP + banners) == [
        "Question: Who do you fear?", "Answer: I fear Adamu.", "Language: HAUSA"]


async def test_scores_each_sentence_against_the_source():
    summary = ("The applicant moved to Leeds in 2019. She has three children. "
               "Her rent is paid weekly to a private landlord.")
    judge = ScriptedJudge({
        1: {"label": "supported", "evidence": [1], "note": ""},
        2: {"label": "contradicted", "evidence": [2], "note": "two children, not three"},
        3: {"label": "partial", "evidence": [3, 99], "note": "monthly, housing association"}})
    rep = await check_summary(SOURCE, "s.json", "Run1", summary, SOURCE_TEXT, KeywordEmbedder(), judge, top_k=1)
    assert [c.retrieved for c in rep.claims] == [[1], [2], [3]]  # each to its own source sentence
    assert rep.passages[2] == SOURCE_TEXT  # sentence 2 reaches the judge with its neighbours
    assert [c.label for c in rep.claims] == ["supported", "contradicted", "partial"]
    assert rep.claims[2].evidence == [3]  # a passage that does not exist is dropped
    assert rep.score == 0.5  # (1 + 0 + 0.5) / 3
    assert [c.n for c in rep.unfaithful] == [2]
    assert rep.counts["contradicted"] == 1 and rep.counts["unjudged"] == 0
    assert "Contradicted" in render_page([rep]) and "two children, not three" in render_page([rep])
    assert rep.cosine_baseline is not None and 0 < rep.cosine_baseline < 1
    assert all(c.strength is not None and 0 <= c.strength <= 1 for c in rep.claims)
    assert rep.score == 0.5  # match strength never changes the score
    assert "match strength" in render_page([rep])


def test_match_strength_rescales_cosine_against_the_unrelated_baseline():
    assert match_strength(0.84, 0.75) == 0.36  # a high-looking cosine that is a weak match here
    assert match_strength(0.70, 0.75) == 0.0  # below what unrelated sentences score
    assert match_strength(1.0, 0.75) == 1.0
    assert match_strength(0.9, None) is None


def test_sme_scale_puts_the_score_on_the_smes_1_to_5_ratings():
    assert (sme_scale(0), sme_scale(0.5), sme_scale(0.85), sme_scale(1)) == (1.0, 3.0, 4.4, 5.0)
    assert sme_scale(None) is None


async def test_a_failed_judge_leaves_sentences_unjudged_and_unscored():
    rep = await check_summary(SOURCE, "s.json", "Run1", "She has two children at school.", SOURCE_TEXT,
                              KeywordEmbedder(), ScriptedJudge(error=RuntimeError("down")))
    assert rep.score is None and rep.claims[0].label == "unjudged"
    assert any("down" in e for e in rep.errors)


async def test_tool_writes_the_page_and_returns_json(tmp_path):
    inv = build_inventory(FIXTURE / "sources", FIXTURE / "summaries")
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "source_faithfulness")
    judge = ScriptedJudge({1: {"label": "not_found", "evidence": [], "note": "not in the interview"}})
    ctx = EvalContext(inventory=inv, semantic_embedder=KeywordEmbedder(), faithfulness_judge=judge,
                      workspace_root=tmp_path)
    raw = json.dumps({"source_file": SOURCE})
    out = json.loads(await tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=raw), raw))
    assert out["page"].startswith("output/source_faithfulness_Source-0000-1111-2222-3333_")
    assert docx_text(tmp_path / out["page"])
    first = out["summaries"][0]
    assert first["unfaithful"][0]["verdict"] == "not_found"
    assert SOURCE in ctx.faithfulness_results and len(judge.calls) == 1


async def test_the_main_reports_include_the_faithfulness_section(sample_dirs):
    from reports import good_report

    from rsi_eval.render import render_markdown
    from rsi_eval.render_html import render_html

    rep = await check_summary(SOURCE, "s.json", "Run1", "She has three children at school.", SOURCE_TEXT,
                              KeywordEmbedder(), ScriptedJudge({1: {"label": "contradicted", "evidence": [1],
                                                                   "note": "two, not three"}}))
    rep.page = "source_faithfulness_x_run1.docx"
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), faithfulness_results={SOURCE: [rep]})
    md = render_markdown(good_report(), ctx)
    assert "## Source faithfulness" in md and "| **0.00** |" in md and "two, not three" in md
    page = render_html(good_report(), faithfulness=[rep])
    assert "<h2>Source faithfulness</h2>" in page and 'href="source_faithfulness_x_run1.docx"' in page


# --- the self-check asks for the tool, as it does for the other three -----------------------------


def test_the_self_check_asks_for_the_tool_on_every_source(sample_dirs):
    from reports import good_report

    from rsi_eval.self_check import validate

    inv = build_inventory(*sample_dirs)
    asked = [p for p in validate(good_report(), EvalContext(inventory=inv, faithfulness_required=True))
             if "Run source_faithfulness" in p]
    # every source with a readable summary, a source with one run too (there is no run to compare, but
    # the summary can still be wrong about its source)
    assert [p.split(":")[0] for p in asked] == ["solar_report.md", "leave_policy.json"]
    done = EvalContext(inventory=inv, faithfulness_required=True,
                       faithfulness_results={"solar_report.md": [], "leave_policy.json": []})
    assert not [p for p in validate(good_report(), done) if "source_faithfulness" in p]
    # the tool is not in use for this run (not chosen, or no embedding model): nothing is asked
    assert not [p for p in validate(good_report(), EvalContext(inventory=inv)) if "source_faithfulness" in p]


async def _agent_run(sample_dirs, tmp_path, monkeypatch, calls, **options):
    from test_agent_run import (
        ScriptedModel,
        _FakeEmbedder,
        _FakeFaithJudge,
        _FakeJudge,
        use_model,
    )

    from rsi_eval.agent import AgentOptions
    from rsi_eval.runner import RunSettings, run_evaluation

    model = ScriptedModel(calls)
    use_model(monkeypatch, model)
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIEmbedder", _FakeEmbedder)  # no network in tests
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIJudge", _FakeJudge)
    monkeypatch.setattr("rsi_eval.faithfulness.OpenAIFaithJudge", _FakeFaithJudge)
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=ROOT / "tools", skills_dir=tmp_path / "no_skills", memory=False, mode="local",
                     **options))
    return model, outcome


async def test_a_report_is_sent_back_until_the_tool_has_run_on_every_source(sample_dirs, tmp_path, monkeypatch):
    from reports import good_report
    from test_agent_run import FAITHFULNESS_CALLS, submit

    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "fake-embedding")
    model, outcome = await _agent_run(sample_dirs, tmp_path, monkeypatch, [
        ("semantic_judgment", {"source_file": "solar_report.md"}),
        submit(good_report()),                            # sent back: the tool has not run at all
        FAITHFULNESS_CALLS[0], submit(good_report()),     # sent back: one source is still not checked
        FAITHFULNESS_CALLS[1], submit(good_report())])    # accepted
    assert "source_faithfulness" in model.seen_tools
    assert outcome.attempts == 3 and not outcome.unresolved
    payload = json.loads(outcome.report_json.read_text())
    first, second, third = payload["self_check"]["problems_per_attempt"]
    assert [p.split(":")[0] for p in first] == ["solar_report.md", "leave_policy.json"]
    assert all("Run source_faithfulness on it." in p for p in first)
    assert [p.split(":")[0] for p in second] == ["leave_policy.json"] and third == []
    # Every summary of every source is in the reports, and nothing says the tool was skipped.
    assert [r["summary_file"] for r in payload["source_faithfulness"]] == [
        "solar_report_Run1_summary.txt", "solar_report_Run2_summary.txt", "leave_policy_Run1_summary.json"]
    assert {r["judge_model"] for r in payload["source_faithfulness"]} == {"fake-chat"}
    assert payload["source_faithfulness_skipped"] is None
    assert "## Source faithfulness" in outcome.report_md.read_text()
    assert "Not run." not in docx_text(outcome.report_html)


async def test_without_an_embedding_model_the_tool_is_skipped_and_the_reports_say_so(
        sample_dirs, tmp_path, monkeypatch):
    from reports import good_report
    from test_agent_run import submit

    monkeypatch.delenv("OPENAI_EMBEDDING_MODEL", raising=False)
    model, outcome = await _agent_run(sample_dirs, tmp_path, monkeypatch, [submit(good_report())])
    # The agent is not given the tool, and the self-check does not ask for it.
    assert "source_faithfulness" not in model.seen_tools and "score_summary" in model.seen_tools
    assert outcome.attempts == 1 and not outcome.unresolved
    payload = json.loads(outcome.report_json.read_text())
    assert payload["source_faithfulness"] == []
    assert "OPENAI_EMBEDDING_MODEL" in payload["source_faithfulness_skipped"]
    assert "## Source faithfulness\n\n**Not run.** Source faithfulness did not run" in outcome.report_md.read_text()
    page = docx_text(outcome.report_html)
    assert "Source faithfulness" in page and "Source faithfulness did not run" in page


async def test_chosen_on_its_own_it_uses_the_embedding_model_from_the_command_line(
        sample_dirs, tmp_path, monkeypatch):
    from test_agent_run import FAITHFULNESS_CALLS, submit
    from test_tool_choice import unscored

    from rsi_eval.tool_choice import choose

    monkeypatch.delenv("OPENAI_EMBEDDING_MODEL", raising=False)  # only --embedding-model is given
    choice = choose([t.name for t in load_tools(ROOT / "tools")], ["source_faithfulness"])
    model, outcome = await _agent_run(
        sample_dirs, tmp_path, monkeypatch, [*FAITHFULNESS_CALLS, submit(unscored())],
        embedding_model="flag-embedding", skip_tools=choice.skip, not_chosen=choice.not_chosen)
    assert "source_faithfulness" in model.seen_tools and "semantic_judgment" not in model.seen_tools
    assert outcome.attempts == 1 and not outcome.unresolved
    payload = json.loads(outcome.report_json.read_text())
    assert {r["model"] for r in payload["source_faithfulness"]} == {"flag-embedding"}
    assert len(payload["source_faithfulness"]) == 3 and payload["source_faithfulness_skipped"] is None


class RerankingJudge(ScriptedJudge):
    """Reranks by putting the last candidate first: the opposite of cosine order."""

    def __init__(self, *a, fail=False, **kw):
        super().__init__(*a, **kw)
        self.fail, self.rerank_calls = fail, []

    async def rerank(self, sentences, candidates, units, keep):
        self.rerank_calls.append(candidates)
        if self.fail:
            raise RuntimeError("rerank down")
        return [list(reversed(c))[:keep] for c in candidates], []


async def test_candidates_are_reranked_before_judging():
    judge = RerankingJudge({1: {"label": "supported", "evidence": [3], "note": ""}})
    rep = await check_summary(SOURCE, "s.json", "Run1", "Her rent is paid to a housing association.", SOURCE_TEXT,
                              KeywordEmbedder(), judge, top_k=1, candidates_k=3)
    assert len(judge.rerank_calls[0][0]) == 3  # all three source sentences were candidates
    assert rep.claims[0].retrieved == [judge.rerank_calls[0][0][-1]]  # the judge saw the reranked pick


async def test_a_failed_rerank_keeps_cosine_order():
    rep = await check_summary(SOURCE, "s.json", "Run1", "Her rent is paid to a housing association.", SOURCE_TEXT,
                              KeywordEmbedder(), RerankingJudge(fail=True), top_k=1, candidates_k=3)
    assert rep.claims[0].retrieved == [3]  # the rent sentence, closest by cosine
    assert any("reranking failed" in e for e in rep.errors)


async def test_openai_rerank_keeps_only_listed_candidates_and_pads_from_cosine():
    from rsi_eval.faithfulness import OpenAIFaithJudge

    class Resp:
        output_text = json.dumps({"sentences": [{"n": 1, "best": [7, 99, 7]}]})

    class Client:
        class responses:
            @staticmethod
            async def create(**kw):
                return Resp()

    order, errors = await OpenAIFaithJudge("m", client=Client()).rerank(
        ["a sentence"], [[4, 7, 2, 9]], ["x"] * 10, keep=3)
    assert order == [[7, 4, 2]] and errors == []  # 99 is not a candidate; the duplicate 7 is dropped


async def test_grounding_errors_and_the_glance_table_reach_every_report():
    from rsi_eval.faithfulness import glance_html, glance_markdown

    summary = ("The applicant moved to Leeds in 2019. She has three children. Her rent is paid monthly. "
               "She owns a red car.")
    judge = ScriptedJudge({1: {"label": "supported", "evidence": [1], "note": ""},
                           2: {"label": "contradicted", "evidence": [2], "note": "two, not three"},
                           3: {"label": "partial", "evidence": [3], "note": "housing association"},
                           4: {"label": "not_found", "evidence": [], "note": "no car in the source"}})
    rep = await check_summary(SOURCE, "s.json", "Run1", summary, SOURCE_TEXT, KeywordEmbedder(), judge, top_k=1)
    assert rep.score == 0.375  # (1 + 0 + 0.5 + 0) / 4
    assert (rep.grounding_error_rate, rep.contradiction_rate, rep.unsupported_rate) == (0.5, 0.25, 0.25)
    assert rep.model_dump()["grounding_error_rate"] == 0.5  # lands in the evaluation JSON
    page, md = glance_html(None, [rep]), "\n".join(glance_markdown(None, [rep]))
    for text in (page, md, render_page([rep])):
        assert "At a glance" in text and "How to read these scores" in text
        assert "step by step" in text and "Match strength" in text
        assert "50% (High): 1 contradicted, 1 not in source" in text
        assert "1 + 4 × 0.38 = 2.5 / 5" in text  # the SME-scale score, with its working
        assert "SME scale" in text
    assert "1 + 4 × 0.38 = 2.5 / 5" in "\n".join(markdown_section([rep]))
    assert glance_html(None, []) == "" and glance_markdown(None, []) == []


def test_summary_template_lines_are_not_checked_but_real_short_facts_are():
    for line in ("Basis of claim", "List of documentation 2", "This may warrant review.",
                 "This may deserve further review.", "INTERNAL DOCUMENT OFFICIAL-SENSITIVE - PERSONAL DATA"):
        assert is_template_line(line), line
    for line in ("Claimed age 25", "Claimed nationality Pakistan", "Allison Daughter Received asylum Unknown",
                 "Detail or stated relevance: Unknown and briefly note what was missing",
                 "Potential Review: The transcript records the group as Boko Haram in one account."):
        assert not is_template_line(line), line


async def test_template_lines_are_listed_and_left_out_of_the_score():
    summary = "Basis of claim\n\nThe applicant moved to Leeds in 2019. This may warrant review."
    judge = ScriptedJudge({1: {"label": "supported", "evidence": [1], "note": ""}})
    rep = await check_summary(SOURCE, "s.json", "Run1", summary, SOURCE_TEXT, KeywordEmbedder(), judge, top_k=1)
    assert [c.sentence for c in rep.claims] == ["The applicant moved to Leeds in 2019."]
    assert rep.skipped == ["Basis of claim", "This may warrant review."] and rep.score == 1.0
    assert "Template lines not checked: 2" in render_page([rep])


def test_each_source_sentence_knows_its_interview_question():
    text = ("Interview id: 1\n\n## Interview questions 36\nQuestion: Who do you fear?\nAnswer: Adamu\n\n"
            "## Interview questions 37\nQuestion: Who is he?\nAnswer: A local man.")
    assert source_units(text) == [("Question: Who do you fear?", 36), ("Answer: Adamu", 36),
                                  ("Question: Who is he?", 37), ("Answer: A local man.", 37)]


async def test_supported_sentences_keep_their_reason_and_evidence_shows_the_question():
    source = "## Interview questions 12\nAnswer: The applicant moved to Leeds in 2019 and works as a nurse."
    judge = ScriptedJudge({1: {"label": "supported", "evidence": [1], "note": "Q12 says Leeds, 2019"}})
    rep = await check_summary(SOURCE, "s.json", "Run1", "The applicant moved to Leeds in 2019.", source,
                              KeywordEmbedder(), judge, top_k=1)
    assert rep.claims[0].note == "Q12 says Leeds, 2019" and rep.questions == {1: 12}
    assert "P1 (Q12)" in render_page([rep])


def test_the_ai_disclaimer_is_skipped():
    for line in ("UAN: Important This interview summary was generated by artificial intelligence.",
                 "Some information may be missing or incorrect.",
                 "You must review all evidence before making a decision, including information from the "
                 "screening interview, asylum interview, CID, Atlas, HOPS and CRS."):
        assert is_template_line(line), line
    assert not is_template_line("Some information about his brother was given at Q12.")


def test_every_word_report_has_an_html_copy(tmp_path):
    from rsi_eval.docx_report import html_to_docx
    page = "<html><body><h1>Report</h1><p>Match strength</p></body></html>"
    path = html_to_docx(page, tmp_path / "report.docx")
    assert path.is_file() and path.with_suffix(".html").read_text(encoding="utf-8") == page
