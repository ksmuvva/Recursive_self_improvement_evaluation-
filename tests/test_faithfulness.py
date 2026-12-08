"""Tool five: source faithfulness. Each summary sentence against the source: retrieval by embeddings,
verdict (supported / partial / contradicted / not_found) by the chat model."""

import json
from pathlib import Path

from agents.tool_context import ToolContext

from rsi_eval.discovery import load_tools
from rsi_eval.faithfulness import check_summary, render_page, source_passages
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


def test_passages_keep_whole_sentences():
    assert source_passages(SOURCE_TEXT, max_words=12) == [
        "The applicant moved to Leeds in 2019 and works as a nurse.",
        "She has two children at the local school.",
        "Her rent is paid monthly to a housing association."]


async def test_scores_each_sentence_against_the_source():
    summary = ("The applicant moved to Leeds in 2019. She has three children. "
               "Her rent is paid weekly to a private landlord.")
    judge = ScriptedJudge({
        1: {"label": "supported", "evidence": [1], "note": ""},
        2: {"label": "contradicted", "evidence": [2], "note": "two children, not three"},
        3: {"label": "partial", "evidence": [3, 99], "note": "monthly, housing association"}})
    # passages of one sentence each, so retrieval is exact
    rep = await check_summary(SOURCE, "s.json", "Run1", summary, SOURCE_TEXT, KeywordEmbedder(), judge,
                              top_k=1, passage_words=12)
    assert [c.retrieved for c in rep.claims] == [[1], [2], [3]]
    assert [c.label for c in rep.claims] == ["supported", "contradicted", "partial"]
    assert rep.claims[2].evidence == [3]  # a passage that does not exist is dropped
    assert rep.score == 0.5  # (1 + 0 + 0.5) / 3
    assert [c.n for c in rep.unfaithful] == [2]
    assert rep.counts["contradicted"] == 1 and rep.counts["unjudged"] == 0
    assert "Contradicted" in render_page([rep]) and "two children, not three" in render_page([rep])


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
    assert (tmp_path / out["page"]).read_text().startswith("<!DOCTYPE html>")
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
    rep.page = "source_faithfulness_x_run1.html"
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), faithfulness_results={SOURCE: [rep]})
    md = render_markdown(good_report(), ctx)
    assert "## Source faithfulness" in md and "| **0.00** |" in md and "two, not three" in md
    page = render_html(good_report(), faithfulness=[rep])
    assert "<h2>Source faithfulness</h2>" in page and 'href="source_faithfulness_x_run1.html"' in page
