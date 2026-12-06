"""Run the real agent loop and sandbox end to end, with a scripted model instead of an API call."""

import json
from pathlib import Path

from openai.types.responses import ResponseFunctionToolCall
from reports import good_report

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage
from rsi_eval import agent as agent_module
from rsi_eval.agent import AgentOptions
from rsi_eval.runner import RunSettings, run_evaluation


class ScriptedModel(Model):
    """Submits a flawed report first, then a corrected one, recording what it was shown."""

    def __init__(self, reports):
        self.reports = list(reports)
        self.seen_tools: list[str] = []
        self.seen_inputs: list = []
        self.instructions = ""

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema,
                           handoffs, tracing, *, previous_response_id, conversation_id, prompt):
        self.instructions = system_instructions or ""
        self.seen_tools = [t.name for t in tools]
        self.seen_inputs.append(input)
        report = self.reports.pop(0)
        call = ResponseFunctionToolCall(
            id=f"fc_{len(self.reports)}", call_id=f"call_{len(self.reports)}", type="function_call",
            name="submit_evaluation", arguments=json.dumps({"report": report.model_dump()}),
        )
        return ModelResponse(output=[call], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


async def test_agent_revises_until_self_check_passes(sample_dirs, tmp_path, monkeypatch):
    flawed = good_report()
    flawed.evaluations[0].runs[1].issues[0].source_quote = "production beat the forecast"
    model = ScriptedModel([flawed, good_report()])

    real_build = agent_module.build_agent

    def build_with_fake_model(options, manifest=None):
        agent = real_build(options, manifest)
        agent.model = model
        return agent

    monkeypatch.setattr("rsi_eval.runner.build_agent", build_with_fake_model)
    monkeypatch.chdir(tmp_path)  # input folders outside the working directory must still work

    sources, summaries = sample_dirs
    outcome = await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=tmp_path / "no_tools", skills_dir=tmp_path / "no_skills", memory=False),
    )

    # The agent was rejected once, saw why, and its second submission was accepted.
    assert outcome.attempts == 2
    assert outcome.unresolved == []
    second_turn_input = json.dumps(model.seen_inputs[1], default=str)
    assert "REJECTED" in second_turn_input and "production beat the forecast" in second_turn_input

    # The agent had its workspace tools as well as the self-check tool.
    assert "submit_evaluation" in model.seen_tools
    assert len(model.seen_tools) > 1
    assert "RSIEvaluator" in model.instructions

    # Reports were written, and lessons were kept for next time.
    saved = json.loads(outcome.report_json.read_text())
    assert saved["self_check"]["attempts"] == 2
    assert len(saved["self_check"]["problems_per_attempt"][0]) == 1
    assert "solar_report_Run2_summary.txt" in outcome.report_md.read_text()
    lessons = (tmp_path / "state" / "lessons.jsonl").read_text().splitlines()
    assert json.loads(lessons[0])["lessons"] == ["Check numeric claims against the source first."]
