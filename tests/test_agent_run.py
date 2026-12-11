"""Run the real agent loop end to end in both modes, with a scripted model instead of an API call."""

from conftest import docx_text
import json

import pytest
from openai.types.responses import (
    Response,
    ResponseCompletedEvent,
    ResponseCreatedEvent,
    ResponseFunctionToolCall,
)
from reports import good_report

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage
from rsi_eval import agent as agent_module
from rsi_eval.agent import AgentOptions
from rsi_eval.runner import RunSettings, run_evaluation

SKILL = "---\nname: faithfulness-check\ndescription: Check every claim.\n---\nStep 1: split claims.\n"


def submit(report):
    return ("submit_evaluation", {"report": report.model_dump()})


class ScriptedModel(Model):
    """Makes the scripted tool calls in order, recording what it was shown."""

    def __init__(self, calls):
        self.calls = list(calls)
        self.seen_tools: list[str] = []
        self.seen_inputs: list = []
        self.instructions = ""

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema,
                           handoffs, tracing, *, previous_response_id, conversation_id, prompt):
        self.instructions = system_instructions or ""
        self.seen_tools = [t.name for t in tools]
        self.seen_inputs.append(input)
        name, args = self.calls.pop(0)
        n = len(self.calls)
        call = ResponseFunctionToolCall(id=f"fc_{n}", call_id=f"call_{n}", type="function_call",
                                        name=name, arguments=json.dumps(args))
        return ModelResponse(output=[call], usage=Usage(), response_id=None)

    async def stream_response(self, system_instructions, input, model_settings, tools, output_schema,
                              handoffs, tracing, *, previous_response_id=None, conversation_id=None,
                              prompt=None):
        """The runner streams, so the scripted call is sent as a created + completed stream."""
        got = await self.get_response(system_instructions, input, model_settings, tools, output_schema,
                                      handoffs, tracing, previous_response_id=previous_response_id,
                                      conversation_id=conversation_id, prompt=prompt)
        response = Response(id="resp_1", created_at=0, model="scripted", object="response", output=got.output,
                            tool_choice="auto", tools=[], parallel_tool_calls=False)
        yield ResponseCreatedEvent(type="response.created", response=response, sequence_number=0)
        yield ResponseCompletedEvent(type="response.completed", response=response, sequence_number=1)


def use_model(monkeypatch, model):
    for name in ("build_local_agent", "build_sandbox_agent"):
        real = getattr(agent_module, name)

        def patched(*a, _real=real, **kw):
            built = _real(*a, **kw)
            built.model = model
            return built

        monkeypatch.setattr(f"rsi_eval.runner.{name}", patched)


async def run(sample_dirs, tmp_path, mode, skills_dir=None):
    sources, summaries = sample_dirs
    return await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=tmp_path / "no_tools", skills_dir=skills_dir or tmp_path / "no_skills",
                     memory=False, mode=mode),
    )


class _FakeEmbedder:
    def __init__(self, model):
        self.model = model

    async def embed(self, texts):
        return [[1.0, float(len(t) % 7)] for t in texts]


class _FakeJudge:
    """Stands in for the chat model that gives the verdicts: every sentence is in the other run."""

    def __init__(self, model, **kwargs):
        self.model = "fake-chat"

    async def judge(self, this, other):
        from rsi_eval.semantic_judgment import Verdict

        return {n: Verdict(n=n, label="same", match=[1]) for n in range(1, len(this) + 1)}, []


class _FakeFaithJudge:
    """Stands in for the chat model that checks each sentence against the source: all supported."""

    def __init__(self, model, **kwargs):
        self.model = "fake-chat"

    async def judge(self, sentences, retrieved, passages):
        return {n: {"label": "supported", "evidence": retrieved[n - 1][:1], "note": ""}
                for n in range(1, len(sentences) + 1)}, []


# With an embedding model set, the self-check asks for source_faithfulness on every source.
FAITHFULNESS_CALLS = [("source_faithfulness", {"source_file": "solar_report.md"}),
                      ("source_faithfulness", {"source_file": "leave_policy.json"})]


@pytest.mark.parametrize("mode", ["sandbox", "local"])
async def test_agent_revises_until_self_check_passes(mode, sample_dirs, tmp_path, monkeypatch):
    flawed = good_report()
    flawed.evaluations[0].runs[1].issues[0].source_quote = "production beat the forecast"
    model = ScriptedModel([submit(flawed), submit(good_report())])
    use_model(monkeypatch, model)
    monkeypatch.chdir(tmp_path)  # input folders outside the working directory must still work

    outcome = await run(sample_dirs, tmp_path, mode)

    # The agent was rejected once, saw why, and its second submission was accepted.
    assert outcome.attempts == 2
    assert outcome.unresolved == []
    second_turn_input = json.dumps(model.seen_inputs[1], default=str)
    assert "REJECTED" in second_turn_input and "production beat the forecast" in second_turn_input

    # The agent had its workspace tools as well as the self-check tool.
    assert "submit_evaluation" in model.seen_tools
    assert len(model.seen_tools) > 1
    assert "RSIEvaluator" in model.instructions
    assert "Scoring rubric: SME summary evaluation metrics" in model.instructions

    # Reports were written, and lessons were kept for next time.
    saved = json.loads(outcome.report_json.read_text())
    assert saved["self_check"]["attempts"] == 2
    assert len(saved["self_check"]["problems_per_attempt"][0]) == 1
    md = outcome.report_md.read_text()
    assert "solar_report_Run2_summary.txt" in md
    assert "consistency: 2/5 (Poor)" in md and "Scores considered" in md
    lessons = (tmp_path / "state" / "lessons.jsonl").read_text().splitlines()
    assert json.loads(lessons[0])["lessons"] == ["Check numeric claims against the source first."]
    assert json.loads(lessons[0])["trusted"] is True
    assert saved["status"] == "complete" and saved["unreliable_runs"] == [] and saved["not_evaluated"] == []


async def test_local_mode_tools_work_on_the_workspace(sample_dirs, tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    (skills / "faithfulness-check").mkdir(parents=True)
    (skills / "faithfulness-check" / "SKILL.md").write_text(SKILL)
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "lessons.jsonl").write_text(
        json.dumps({"lessons": ["Watch for invented numbers."]}) + "\n")

    model = ScriptedModel([
        ("list_files", {"path": "inputs/text"}),
        ("read_file", {"path": "inputs/text/sources/solar_report.md.txt", "start_line": 1,
                       "max_lines": 3}),
        ("read_file", {"path": "../../etc/passwd", "start_line": 1, "max_lines": 3}),
        ("load_skill", {"name": "faithfulness-check"}),
        ("write_file", {"path": "inputs/sources/solar_report.md", "content": "tampered"}),
        submit(good_report()),
    ])
    use_model(monkeypatch, model)
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=tmp_path / "no_tools", skills_dir=skills, mode="local"),
    )

    assert outcome.attempts == 1
    assert {"list_files", "read_file", "write_file", "load_skill"} <= set(model.seen_tools)
    # Skill index and earlier lessons are in the instructions.
    assert "faithfulness-check" in model.instructions
    assert "Watch for invented numbers." in model.instructions

    transcript = json.dumps(model.seen_inputs[-1], default=str)
    assert "inputs/text/sources/solar_report.md.txt" in transcript  # list_files
    assert "Community Solar Pilot" in transcript  # read_file
    assert "outside the workspace" in transcript  # path escape refused
    assert "Step 1: split claims." in transcript  # load_skill
    assert "only write under output/" in transcript  # inputs are read-only
    assert sources.joinpath("solar_report.md").read_text().startswith("# Community Solar Pilot")


@pytest.mark.parametrize("mode", ["sandbox", "local"])
async def test_agent_uses_tool_one(mode, sample_dirs, tmp_path, monkeypatch):
    """The repo's tool one is loaded from tools/ and works inside the real agent loop."""
    from pathlib import Path

    findings = [f.model_dump() for f in good_report().evaluations[0].runs[1].scores[3].findings]
    model = ScriptedModel([
        ("find_evaluation_cases", {}),
        ("open_evaluation_case", {"source_file": "solar_report.md", "summary_files": None}),
        ("allowed_score_range", {"criterion": "consistency", "source_file": "solar_report.md",
                                 "summary_file": "solar_report_Run2_summary.txt", "findings": findings}),
        ("write_html_report", {"report": good_report().model_dump(), "file_name": "draft"}),
        ("semantic_judgment", {"source_file": "solar_report.md"}),
        *FAITHFULNESS_CALLS,
        submit(good_report()),
    ])
    use_model(monkeypatch, model)
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIEmbedder", _FakeEmbedder)  # no network in tests
    monkeypatch.setattr("rsi_eval.semantic_judgment.OpenAIJudge", _FakeJudge)
    monkeypatch.setattr("rsi_eval.faithfulness.OpenAIFaithJudge", _FakeFaithJudge)
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "fake-embedding")
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=Path(__file__).resolve().parents[1] / "tools",
                     skills_dir=tmp_path / "no_skills", memory=False, mode=mode),
    )
    assert outcome.attempts == 1
    transcript = json.dumps(model.seen_inputs[-1], default=str)
    assert "2 runs: compare them" in transcript
    assert "A1: The Riverside solar pilot linked 120 households" in transcript
    assert "Allowed score for consistency: 1 to 2." in transcript
    # The agent's report is copied out, and the final report is written as a Word document too.
    assert docx_text(tmp_path / "out" / "draft.docx")
    from docx import Document
    final = Document(str(outcome.report_html))
    assert outcome.report_html.suffix == ".docx" and final.tables and "Summary evaluation report" in docx_text(
        outcome.report_html)


@pytest.mark.parametrize("memory", [True, False])
async def test_the_run_hands_earlier_lessons_to_the_scorers(sample_dirs, tmp_path, monkeypatch, memory):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "lessons.jsonl").write_text(
        json.dumps({"lessons": ["Watch for invented numbers."], "trusted": True}) + "\n"
        + json.dumps({"lessons": ["A lesson from a run that failed."], "trusted": False}) + "\n")
    seen = {}

    async def fake_run(inv, settings, options, context):
        seen["lessons"] = context.lessons  # what score_summary will pass to the metric scorers
        return good_report()

    monkeypatch.setattr("rsi_eval.runner._run_local", fake_run)
    sources, summaries = sample_dirs
    await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=tmp_path / "no_tools", skills_dir=tmp_path / "no_skills",
                     memory=memory, mode="local"),
    )
    assert seen["lessons"] == (["Watch for invented numbers."] if memory else [])


async def test_agent_can_write_a_note(sample_dirs, tmp_path, monkeypatch):
    """The note tool gives a turn that is not real work a tool call to end on."""
    from pathlib import Path

    model = ScriptedModel([("note", {"text": "Plan: read the source first."}), submit(good_report())])
    use_model(monkeypatch, model)
    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=Path(__file__).resolve().parents[1] / "tools",
                     skills_dir=tmp_path / "no_skills", memory=False, mode="local"),
    )
    assert outcome.attempts == 1
    assert "finish with submit_evaluation" in json.dumps(model.seen_inputs[-1], default=str)
