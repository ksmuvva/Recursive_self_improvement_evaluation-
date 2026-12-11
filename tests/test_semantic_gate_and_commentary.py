"""Semantic judgment runs only with an embedding model in .env, and the CLI narrates the agent's work."""

from conftest import docx_text
import io
import json
from pathlib import Path
from types import SimpleNamespace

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
from rsi_eval.cli import _parser, semantic_status
from rsi_eval.commentary import Commentary, describe_call, describe_output
from rsi_eval.env import EMBEDDING_MODEL_ENV, embedding_model_from_env, load_env_file
from rsi_eval.runner import RunSettings, run_evaluation

TOOLS = Path(__file__).resolve().parents[1] / "tools"


# --- .env -------------------------------------------------------------------------------


def test_env_file_is_read_and_the_shell_wins(tmp_path, monkeypatch):
    monkeypatch.delenv(EMBEDDING_MODEL_ENV, raising=False)
    monkeypatch.setenv("RSI_TEST_SHELL", "from-shell")
    env = tmp_path / ".env"
    env.write_text("# comment\n\nexport OPENAI_EMBEDDING_MODEL='text-embedding-3-small'  \n"
                   "RSI_TEST_SHELL=from-file\nRSI_TEST_PLAIN=abc # trailing comment\nnot a setting\n")
    monkeypatch.delenv("RSI_TEST_PLAIN", raising=False)
    loaded = load_env_file(env)
    assert embedding_model_from_env() == "text-embedding-3-small"
    assert set(loaded) == {EMBEDDING_MODEL_ENV, "RSI_TEST_PLAIN"}
    import os
    assert os.environ["RSI_TEST_SHELL"] == "from-shell" and os.environ["RSI_TEST_PLAIN"] == "abc"
    assert load_env_file(tmp_path / "missing.env") == []


def test_an_empty_setting_counts_as_not_set(monkeypatch):
    monkeypatch.setenv(EMBEDDING_MODEL_ENV, "   ")
    assert embedding_model_from_env() is None


def test_cli_says_in_one_line_whether_semantic_judgment_runs(monkeypatch):
    monkeypatch.delenv(EMBEDDING_MODEL_ENV, raising=False)
    off = semantic_status(["score_summary", "semantic_judgment"], None)
    assert off.startswith("Semantic judgment: skipped") and EMBEDDING_MODEL_ENV in off and "\n" not in off
    monkeypatch.setenv(EMBEDDING_MODEL_ENV, "text-embedding-3-large")
    assert semantic_status(["semantic_judgment"], None) == (
        "Semantic judgment: on, embedding model text-embedding-3-large (from OPENAI_EMBEDDING_MODEL)")
    assert "from --embedding-model" in semantic_status(["semantic_judgment"], "my-model")
    assert semantic_status(["score_summary"], None) is None  # tool not installed: nothing to say


def test_cli_has_quiet_and_show_reasoning_flags():
    args = _parser().parse_args(["--source", "a", "--summaries", "b", "--quiet", "--show-reasoning"])
    assert args.quiet and args.show_reasoning and args.env_file == Path(".env")


# --- the gate, end to end ------------------------------------------------------------


async def _run(mode, sample_dirs, tmp_path, monkeypatch, calls, commentary=None):
    model = ScriptedModel(calls)
    use_model(monkeypatch, model)
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIEmbedder", _FakeEmbedder)  # no network in tests
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIJudge", _FakeJudge)
    monkeypatch.setattr("rsi_eval.faithfulness.OpenAIFaithJudge", _FakeFaithJudge)
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=TOOLS, skills_dir=tmp_path / "no_skills", memory=False, mode=mode),
        commentary=commentary,
    )
    return model, outcome


@pytest.mark.parametrize("mode", ["sandbox", "local"])
async def test_without_an_embedding_model_semantic_judgment_is_skipped_cleanly(
        mode, sample_dirs, tmp_path, monkeypatch):
    monkeypatch.delenv(EMBEDDING_MODEL_ENV, raising=False)
    model, outcome = await _run(mode, sample_dirs, tmp_path, monkeypatch,
                                [("find_evaluation_cases", {}), submit(good_report())])
    # The agent is not given the tool, and the self-check does not ask for it.
    assert "semantic_judgment" not in model.seen_tools and "score_summary" in model.seen_tools
    assert outcome.attempts == 1 and not outcome.unresolved
    # Every report says it did not run, so nobody mistakes it for a score.
    payload = json.loads(outcome.report_json.read_text())
    assert payload["semantic_judgment"] == []
    assert EMBEDDING_MODEL_ENV in payload["semantic_judgment_skipped"]
    assert "Not run." in docx_text(outcome.report_html)
    assert "**Not run.**" in outcome.report_md.read_text()


@pytest.mark.parametrize("mode", ["sandbox", "local"])
async def test_with_an_embedding_model_semantic_judgment_runs(mode, sample_dirs, tmp_path, monkeypatch):
    monkeypatch.setenv(EMBEDDING_MODEL_ENV, "fake-embedding")
    model, outcome = await _run(mode, sample_dirs, tmp_path, monkeypatch, [
        ("semantic_judgment", {"source_file": "solar_report.md"}), *FAITHFULNESS_CALLS, submit(good_report())])
    assert "semantic_judgment" in model.seen_tools
    payload = json.loads(outcome.report_json.read_text())
    assert payload["semantic_judgment_skipped"] is None
    assert payload["semantic_judgment"][0]["model"] == "fake-embedding"
    assert payload["semantic_judgment"][0]["judge_model"] == "fake-chat"  # the verdicts come from the chat model
    assert "Not run." not in docx_text(outcome.report_html)


async def test_with_the_model_set_the_self_check_still_asks_for_it(sample_dirs, tmp_path, monkeypatch):
    monkeypatch.setenv(EMBEDDING_MODEL_ENV, "fake-embedding")
    _, outcome = await _run("local", sample_dirs, tmp_path, monkeypatch, [
        *FAITHFULNESS_CALLS, submit(good_report()),
        ("semantic_judgment", {"source_file": "solar_report.md"}), submit(good_report())])
    assert outcome.attempts == 2  # the first submission was sent back: runs not compared


# --- live commentary -----------------------------------------------------------------


@pytest.mark.parametrize("mode", ["sandbox", "local"])
async def test_the_agent_run_is_narrated_line_by_line(mode, sample_dirs, tmp_path, monkeypatch):
    monkeypatch.setenv(EMBEDDING_MODEL_ENV, "fake-embedding")
    out = io.StringIO()
    await _run(mode, sample_dirs, tmp_path, monkeypatch, [
        ("find_evaluation_cases", {}),
        ("semantic_judgment", {"source_file": "solar_report.md"}),
        *FAITHFULNESS_CALLS,
        submit(good_report()),
    ], commentary=Commentary(stream=out))
    lines = out.getvalue().splitlines()
    text = "\n".join(lines)
    assert "Starting: 2 source(s), 3 summary file(s)" in text
    assert "Agent RSIEvaluator is running" in text
    assert "Thinking (model turn 1)..." in text and "Thinking (model turn 3)..." in text
    assert "-> find_evaluation_cases: finding the sources and their summary runs" in text
    assert "-> semantic_judgment: comparing the meaning of the runs of solar_report.md" in text
    assert "   embedding 2 runs of solar_report.md with fake-embedding" in text  # from inside the tool
    assert "; verdicts from fake-chat" in text
    assert "<- semantic_judgment: Run1 vs Run2: overall score 1.00 (Same), 0 only in Run1, 0 only in Run2" in text
    assert "<- submit_evaluation: self-check passed, report accepted" in text
    assert all(line.startswith("[") and line.isascii() for line in lines)


async def test_quiet_prints_nothing(sample_dirs, tmp_path, monkeypatch):
    monkeypatch.delenv(EMBEDDING_MODEL_ENV, raising=False)
    out = io.StringIO()
    await _run("local", sample_dirs, tmp_path, monkeypatch, [submit(good_report())],
               commentary=Commentary(enabled=False, stream=out))
    assert out.getvalue() == ""


def _item_event(name, raw, output=None):
    return SimpleNamespace(type="run_item_stream_event", name=name,
                           item=SimpleNamespace(raw_item=raw, output=output))


def test_reasoning_summaries_are_shown_and_only_when_the_sdk_gives_them():
    c = Commentary(stream=io.StringIO())
    with_summary = {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Run2 drops the date."}]}
    assert c.describe(_item_event("reasoning_item_created", with_summary)) == (
        "Reasoning summary: Run2 drops the date.")
    assert c.describe(_item_event("reasoning_item_created", {"type": "reasoning", "summary": []})) is None


def test_tool_lines_name_the_tool_and_what_it_is_for():
    assert describe_call("score_summary", {"source_file": "S.json", "summary_file": "R1.json",
                                           "metrics": ["coherence"]}) == (
        "-> score_summary: scoring R1.json against S.json (coherence)")
    assert describe_call("load_skill", {"name": "fluency"}) == "-> load_skill: loading skill fluency"
    assert describe_call("exec_command", {"cmd": "cat skills/relevance/SKILL.md"}) == (
        "-> exec_command: reading skill relevance")
    assert describe_call("my_new_tool", {"x": 1}) == "-> my_new_tool: x=1"
    scored = json.dumps({"metrics": {"coherence": {"score": {"score": 4}}, "fluency": {"score": {"score": 3}}},
                         "verdict": "fail"})
    assert describe_output("score_summary", scored) == "<- score_summary: coherence 4, fluency 3; verdict fail"
    rejected = "REJECTED (attempt 1 of 5). Fix these problems:\n- a\n- b"
    assert describe_output("submit_evaluation", rejected) == (
        "<- submit_evaluation: self-check rejected the report: 2 problem(s) to fix")
    assert len(describe_output("read_file", "x" * 500)) <= 160


def test_commentary_never_breaks_a_run():
    c = Commentary(stream=io.StringIO())
    c.on_event(SimpleNamespace(type="run_item_stream_event", name="tool_called", item=None))  # no crash
