"""Tool four: semantic judgment. Embeddings held in memory, cosine per pair of runs, bands from a config."""

import json
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from agents.tool_context import ToolContext
from reports import good_report

from rsi_eval.citations import DEFAULT_CITATION_CONFIG, load_citation_config
from rsi_eval.discovery import load_tools
from rsi_eval.inventory import build_inventory
from rsi_eval.render import render_markdown
from rsi_eval.render_html import render_html
from rsi_eval.self_check import EvalContext, validate
from rsi_eval.semantic_judgment import (
    OpenAIEmbedder,
    SemanticConfig,
    chunks,
    cosine,
    judge_runs,
    load_semantic_config,
    prepare_run,
    render_page,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "interview"
SOURCE = "Source-0000-1111-2222-3333.json"


class FakeEmbedder:
    """Maps each text to a fixed vector by keyword, so cosines are known in advance."""

    model = "fake-embedding"

    def __init__(self, vectors=None, error=None):
        self.vectors = vectors or {}
        self.error = error
        self.seen: list[str] = []

    async def embed(self, texts):
        if self.error:
            raise self.error
        self.seen += texts
        out = []
        for t in texts:
            key = next((k for k in self.vectors if k in t), None)
            out.append(self.vectors.get(key, [1.0, 1.0, 1.0]))
        return out


def test_cosine():
    assert cosine([1, 0], [1, 0]) == 1.0
    assert cosine([1, 0], [0, 1]) == 0.0
    assert math.isclose(cosine([1, 1], [1, 0]), 1 / math.sqrt(2))
    assert cosine([0, 0], [1, 0]) == 0.0


def test_bands_come_from_the_config_and_are_easy_to_move(tmp_path):
    cfg = load_semantic_config(ROOT / "rubric" / "semantic_judgment.json")
    assert cfg.band(0.97).label == "Almost the same"
    assert cfg.band(0.65).label == "Partly similar"
    assert cfg.band(0.55).label == "Low similarity"
    assert cfg.band(0.2).label == "Very low similarity"
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"model": "m", "bands": [{"min": 0.5, "label": "Low"}, {"min": 0.8, "label": "High"},
                                                     {"min": -1, "label": "Different"}]}))
    cfg = load_semantic_config(p)
    # A "model" in the settings file is ignored: the model comes only from .env or --embedding-model.
    assert cfg.model == "" and cfg.band(0.85).label == "High" and cfg.band(0.6).label == "Low"
    assert load_semantic_config(tmp_path / "missing.json").band(0.95).label == "Almost the same"


def test_citations_and_metadata_fields_are_left_out():
    cfg = load_citation_config(ROOT / DEFAULT_CITATION_CONFIG)
    run = prepare_run("Run1", "r1.txt", "Name: Ade. The Applicant fears the group. [AIR Question 36-37]",
                      cfg.citation)
    assert run.sentences == ["The Applicant fears the group."]


def test_long_runs_are_split_into_chunks():
    assert chunks(["a b c", "d e", "f g h i"], 5) == ["a b c d e", "f g h i"]
    assert chunks(["one two three four five six"], 3) == ["one two three four five six"]


async def test_every_pair_of_runs_is_compared():
    runs = [prepare_run("Run1", "a", "The father was killed by the group."),
            prepare_run("Run2", "b", "The group killed the father of the man."),
            prepare_run("Run3", "c", "The weather was sunny all week long.")]
    emb = FakeEmbedder({"father was": [1, 0.1], "killed the father": [1, 0.15], "weather": [0.2, 1]})
    rep = await judge_runs("s.json", runs, emb, SemanticConfig())
    assert [(p.run_a, p.run_b) for p in rep.pairs] == [("Run1", "Run2"), ("Run1", "Run3"), ("Run2", "Run3")]
    assert rep.pairs[0].band == "Almost the same"
    assert rep.lowest.run_b == "Run3" and rep.lowest.level == "poor"
    page = render_page(rep)
    assert page.startswith("<!DOCTYPE html>") and "Most different pair" in page and "Very low similarity" in page


async def test_sentence_by_sentence_finds_reworded_and_missing_sentences():
    run1 = prepare_run("Run1", "a", "The father was killed by the group. The man fled to Lagos in May. "
                                    "He has a wife and two children.")
    run2 = prepare_run("Run2", "b", "The group killed his father. He escaped to Lagos. "
                                    "He was beaten by the police in 2019.")
    emb = FakeEmbedder({"father was": [1, 0, 0, 0], "killed his father": [1, 0.05, 0, 0],
                        "fled to Lagos": [0, 1, 0.3, 0], "escaped to Lagos": [0, 1, 1.5, 0],
                        "wife": [0, 0, 0, 1], "police": [0.2, 0, 1, -0.2]})
    rep = await judge_runs("s", [run1, run2], emb, SemanticConfig())
    p = rep.pairs[0]
    assert [m.band for m in p.a_to_b] == ["Same meaning", "Similar / reworded", "No real match"]
    assert p.a_to_b[0].closest == "The group killed his father."
    assert [m.sentence for m in p.only_in_a] == ["He has a wife and two children."]
    assert [m.sentence for m in p.only_in_b] == ["He was beaten by the police in 2019."]
    assert p.coverage_a == round(2 / 3, 4) and p.coverage_b == round(2 / 3, 4)
    assert 0 < p.avg_a_to_b < 1
    page = render_page(rep)
    assert "Only in Run1" in page and '<table class="sent">' in page and "Coverage of Run1 in Run2" in page


async def test_a_failed_embedding_call_is_reported():
    runs = [prepare_run("Run1", "a", "One two three four."), prepare_run("Run2", "b", "Five six seven eight.")]
    rep = await judge_runs("s", runs, FakeEmbedder(error=RuntimeError("no network")), SemanticConfig())
    assert rep.pairs == [] and rep.lowest is None and "no network" in rep.errors[0]


async def test_openai_embedder_batches_and_caches_in_memory():
    calls = []

    class Client:
        class embeddings:  # noqa: N801 - mirrors the SDK's attribute name
            @staticmethod
            async def create(model, input):
                calls.append(list(input))
                return SimpleNamespace(data=[SimpleNamespace(index=i, embedding=[float(len(t)), 1.0])
                                             for i, t in enumerate(input)])

    emb = OpenAIEmbedder("text-embedding-3-small", client=Client())
    assert await emb.embed(["ab", "abc", "ab"]) == [[2.0, 1.0], [3.0, 1.0], [2.0, 1.0]]
    assert await emb.embed(["abc"]) == [[3.0, 1.0]]
    assert calls == [["ab", "abc"]]  # duplicates and repeats are not sent again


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
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "semantic_judgment")
    raw = json.dumps(args)
    return await tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=raw), raw)


async def test_tool_compares_the_runs_and_writes_the_page(two_runs):
    inv, root = two_runs
    emb = FakeEmbedder()
    ctx = EvalContext(inventory=inv, citation_config=load_citation_config(ROOT / DEFAULT_CITATION_CONFIG),
                      semantic_embedder=emb, semantic_required=True, workspace_root=root)
    out = json.loads(await _call(ctx, source_file=SOURCE))
    assert out["page"] == "output/semantic_judgment_Source-0000-1111-2222-3333_run1_run2.html"
    assert (root / out["page"]).read_text().startswith("<!DOCTYPE html>")
    pair = out["pairs"][0]
    assert pair["overall_cosine"] == 1.0 and out["most_different"] == "Run1 vs Run2"
    assert pair["coverage_of_Run1_in_Run2"] == 1.0 and pair["only_in_Run2"] == []
    assert not any("[AIR" in t for t in emb.seen)  # citations are left out
    assert SOURCE in ctx.semantic_results


async def test_tool_explains_when_it_cannot_compare(two_runs):
    inv, _ = two_runs
    assert "No embedding model" in await _call(EvalContext(inventory=inv), source_file=SOURCE)
    one = build_inventory(FIXTURE / "sources", FIXTURE / "summaries")
    assert "needs two or more" in await _call(EvalContext(inventory=one, semantic_embedder=FakeEmbedder()),
                                              source_file=SOURCE)
    assert "Unknown source" in await _call(EvalContext(inventory=inv), source_file="x")


def test_self_check_asks_for_uncompared_runs(sample_dirs):
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), semantic_required=True)
    problems = validate(good_report(), ctx)
    assert any("Run semantic_judgment" in p for p in problems)
    ctx.semantic_required = False
    assert not any("semantic_judgment" in p for p in validate(good_report(), ctx))


async def test_reports_show_semantic_judgment(sample_dirs):
    runs = [prepare_run("Run1", "a", "The panels cut costs by half."),
            prepare_run("Run2", "b", "The panels doubled the costs.")]
    rep = await judge_runs("solar_report.md", runs, FakeEmbedder({"cut": [1, 0], "doubled": [0.5, 0.5]}),
                           SemanticConfig())
    rep.page = "semantic_judgment_solar_report_run1_run2.html"
    ctx = EvalContext(inventory=build_inventory(*sample_dirs), semantic_results={"solar_report.md": rep})
    md = render_markdown(good_report(), ctx)
    assert "## Semantic judgment across runs" in md and "Run1 vs Run2 | 0.71 | Low similarity" not in md
    assert "| solar_report.md | Run1 vs Run2 | 0.71 | Partly similar | 0.71 / 0.71 | 50% / 50% |" not in md
    assert "| solar_report.md | Run1 vs Run2 | 0.71 | Partly similar | 0.71 / 0.71 | 100% / 100% |" in md
    page = render_html(good_report(), semantic=[rep])
    assert "<h2>Semantic judgment across runs</h2>" in page and '<table class="sim">' in page
