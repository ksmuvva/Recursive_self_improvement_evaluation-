"""Tool one's scoring: a model scores each metric with its skill, and code checks the answer."""

import json
from pathlib import Path

import pytest
from openai.types.responses import ResponseOutputMessage, ResponseOutputText
from reports import good_report

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tool_context import ToolContext
from agents.usage import Usage
from rsi_eval.discovery import load_tools
from rsi_eval.inventory import build_inventory
from rsi_eval.rubric import DEFAULT_RUBRIC, load_rubric
from rsi_eval.scorer import score_metric
from rsi_eval.self_check import EvalContext

ROOT = Path(__file__).resolve().parents[1]
RUN2 = {s.criterion: s for s in good_report().evaluations[0].runs[1].scores}


class FakeScorer(Model):
    """Answers each metric from a script; records the instructions and input it was given."""

    def __init__(self, answers: dict[str, list]):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.seen: list[tuple[str, str]] = []

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema,
                           handoffs, tracing, *, previous_response_id, conversation_id, prompt):
        text = input if isinstance(input, str) else "\n".join(str(i.get("content", "")) for i in input)
        metric = text.split("Metric: ", 1)[1].split("\n", 1)[0]
        self.seen.append((system_instructions, text))
        answer = self.answers[metric].pop(0)
        msg = ResponseOutputMessage(
            id="m", type="message", role="assistant", status="completed",
            content=[ResponseOutputText(type="output_text", text=answer.model_dump_json(), annotations=[])],
        )
        return ModelResponse(output=[msg], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


@pytest.fixture
def rubric():
    return load_rubric(ROOT / DEFAULT_RUBRIC)


@pytest.fixture
def inv(sample_dirs):
    return build_inventory(*sample_dirs)


def texts(inv):
    return inv.source_text("solar_report.md"), inv.summary_text("solar_report_Run2_summary.txt")


async def test_scorer_follows_the_skill_and_gets_one_correction(rubric, inv):
    wrong = RUN2["consistency"].model_copy(update={"score": 4})  # three major errors allow 1 to 2
    model = FakeScorer({"consistency": [wrong, RUN2["consistency"]]})
    said = []
    result = await score_metric(rubric.metric("consistency"), rubric, *texts(inv),
                                skills_dir=ROOT / "skills", model=model, say=said.append)
    assert result.tries == 2 and result.problems == []
    assert said == ["consistency: scoring with its skill", "consistency: 4 (allowed 1 to 2), 1 check problem(s)",
                    "consistency: scoring with its skill (correction 1)",
                    "consistency: 2 (allowed 1 to 2), checks passed"]  # the live commentary
    assert result.score.score == 2 and result.allowed == "1 to 2"
    instructions, first_input = model.seen[0]
    assert "# Consistency (SME metric)" in instructions  # the metric's skill is the procedure
    assert "<source>" in first_input and "beat its production forecast" in first_input
    assert "outside the 1 to 2" in model.seen[1][1]  # the correction says what failed


async def test_scorer_reports_what_it_could_not_fix(rubric, inv):
    wrong = RUN2["consistency"].model_copy(update={"score": 5})
    model = FakeScorer({"consistency": [wrong, wrong]})
    result = await score_metric(rubric.metric("consistency"), rubric, *texts(inv),
                                skills_dir=ROOT / "skills", model=model)
    assert result.tries == 2 and result.score.score == 5
    assert any("outside the 1 to 2" in p for p in result.problems)


async def test_fluency_is_scored_without_the_source(rubric, inv):
    model = FakeScorer({"fluency": [RUN2["fluency"]]})
    await score_metric(rubric.metric("fluency"), rubric, *texts(inv), skills_dir=ROOT / "skills", model=model)
    assert "<source>" not in model.seen[0][1]


async def test_score_summary_tool_scores_every_metric(rubric, inv):
    model = FakeScorer({m: [s] for m, s in RUN2.items()})
    ctx = EvalContext(inventory=inv, rubric=rubric, skills_dir=ROOT / "skills", scorer_model=model)
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "score_summary")
    args = json.dumps({"source_file": "solar_report.md", "summary_file": "solar_report_Run2_summary.txt",
                       "metrics": None})
    out = json.loads(await tool.on_invoke_tool(
        ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1", tool_arguments=args), args))
    assert set(out["metrics"]) == {"coherence", "fluency", "relevance", "consistency"}
    assert out["metrics"]["consistency"]["score"]["score"] == 2
    assert all(m["open_problems"] == [] for m in out["metrics"].values())
    assert out["verdict"] == "fail"


async def test_scorers_get_the_lessons_from_earlier_runs(rubric, inv):
    lesson = "Check every date in the summary against the source before scoring consistency."
    model = FakeScorer({m: [s] for m, s in RUN2.items()})
    ctx = EvalContext(inventory=inv, rubric=rubric, skills_dir=ROOT / "skills", scorer_model=model,
                      lessons=[lesson])
    tool = next(t for t in load_tools(ROOT / "tools") if t.name == "score_summary")
    args = json.dumps({"source_file": "solar_report.md", "summary_file": "solar_report_Run2_summary.txt",
                       "metrics": None})
    await tool.on_invoke_tool(ToolContext(context=ctx, tool_name=tool.name, tool_call_id="1",
                                          tool_arguments=args), args)
    assert len(model.seen) == 4
    for instructions, _ in model.seen:  # every metric scorer sees them, after its skill
        assert "# Lessons from earlier runs" in instructions and f"- {lesson}" in instructions
        assert instructions.index("# Skill") < instructions.index("# Lessons from earlier runs")


async def test_scorers_get_no_lessons_section_when_there_are_none(rubric, inv):
    model = FakeScorer({"coherence": [RUN2["coherence"]]})
    await score_metric(rubric.metric("coherence"), rubric, *texts(inv), skills_dir=ROOT / "skills", model=model)
    assert "Lessons from earlier runs" not in model.seen[0][0]
