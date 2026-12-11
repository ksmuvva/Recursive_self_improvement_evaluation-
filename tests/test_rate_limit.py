"""When the model provider says its rate limit was reached, the agent waits and tries again.

The reply can arrive inside the streamed response, with no HTTP status ("Your requests
... have exceeded token rate limit."). It used to end the run and lose its work.
"""

import io
from types import SimpleNamespace

import pytest
import httpx2 as httpx
from openai import APIConnectionError, APIError, APITimeoutError
from openai.types.responses import Response, ResponseCreatedEvent
from reports import good_report
from test_agent_run import ScriptedModel, submit, use_model

from rsi_eval.agent import AgentOptions
from rsi_eval.commentary import Commentary
from rsi_eval.rate_limit import is_busy, is_rate_limit, wait_before
from rsi_eval.runner import RunSettings, run_evaluation

AZURE_MESSAGE = "Your requests to gpt-6.2-astra for gpt-6.2-astra in westeurope have exceeded token rate limit."
AZURE_BUSY = ("The system is currently experiencing high demand and cannot process your request. Your request "
              "exceeds the maximum usage size allowed during peak load. For improved capacity reliability, "
              "consider switching to Provisioned Throughput.")


def stream_error(message: str = AZURE_MESSAGE) -> APIError:
    """What the OpenAI client raises for an error event inside a stream: an APIError with no HTTP status."""
    request = SimpleNamespace(method="POST", url="https://example.test/openai/v1/responses", headers={})
    return APIError(message=message, request=request, body={"message": message})


class FailingModel(ScriptedModel):
    """Answers with ``error`` the first ``failures`` times it is asked, then makes its scripted calls."""

    def __init__(self, calls, failures: int, error: APIError | None = None, after_created: bool = False):
        super().__init__(calls)
        self.failures = failures
        self.error = error or stream_error()
        self.after_created = after_created  # the error comes after the stream's "response.created" event
        self.asked = 0

    async def stream_response(self, *args, **kwargs):
        self.asked += 1
        if self.asked <= self.failures:
            if self.after_created:
                response = Response(id="resp_0", created_at=0, model="scripted", object="response", output=[],
                                    tool_choice="auto", tools=[], parallel_tool_calls=False)
                yield ResponseCreatedEvent(type="response.created", response=response, sequence_number=0)
            raise self.error
        async for event in super().stream_response(*args, **kwargs):
            yield event


def test_a_rate_limit_is_told_by_status_code_or_words():
    assert is_rate_limit(None, None, AZURE_MESSAGE)  # inside a stream there is only the message
    assert is_rate_limit(429, None, "Too Many Requests")
    assert is_rate_limit(None, "rate_limit_exceeded", "Slow down.")
    assert not is_rate_limit(400, "content_filter", "The response was filtered.")
    assert not is_rate_limit(500, None, "Internal server error")
    assert not is_rate_limit(None, None, None)


def test_the_wait_doubles_up_to_a_minute_and_follows_the_provider_when_it_names_a_time():
    assert [wait_before(n) for n in range(1, 7)] == [15.0, 30.0, 60.0, 60.0, 60.0, 60.0]
    assert wait_before(1, retry_after=42.0) == 42.0
    assert wait_before(1, retry_after=3600.0) == 120.0  # never an hour's wait on the provider's word


@pytest.fixture
def waits(monkeypatch):
    """The seconds the runner would have waited before each retry (no real waiting in tests)."""
    seen: list[float] = []

    async def no_sleep(delay: float) -> None:
        seen.append(delay)

    monkeypatch.setattr("agents.run_internal.model_retry._sleep_for_retry", no_sleep)
    return seen


async def _run(sample_dirs, tmp_path, monkeypatch, model, commentary=None):
    use_model(monkeypatch, model)
    sources, summaries = sample_dirs
    return await run_evaluation(
        RunSettings(source_dir=sources, summary_dir=summaries, output_dir=tmp_path / "out",
                    state_dir=tmp_path / "state"),
        AgentOptions(tools_dir=tmp_path / "no_tools", skills_dir=tmp_path / "no_skills", memory=False,
                     mode="local"),
        commentary=commentary)


@pytest.mark.parametrize("after_created", [False, True])
async def test_a_rate_limit_reply_makes_the_agent_wait_and_try_again(
        after_created, sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=2, after_created=after_created)
    out = io.StringIO()
    outcome = await _run(sample_dirs, tmp_path, monkeypatch, model, Commentary(stream=out))
    # The run finished and wrote its report: the two rate-limit replies cost a wait each, nothing more.
    assert outcome.attempts == 1 and outcome.report_json.is_file()
    assert model.asked == 3
    assert waits == [15.0, 30.0]
    said = out.getvalue()
    assert "rate limit was reached: waiting 15s, then trying again (try 1 of 6)" in said
    assert "rate limit was reached: waiting 30s, then trying again (try 2 of 6)" in said


async def test_a_rate_limit_that_does_not_clear_ends_the_run_after_six_tries(
        sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=99)
    with pytest.raises(APIError, match="exceeded token rate limit"):
        await _run(sample_dirs, tmp_path, monkeypatch, model)
    assert waits == [15.0, 30.0, 60.0, 60.0, 60.0, 60.0]  # about four and a half minutes in all, then it stops
    assert model.asked == 7


async def test_another_error_is_not_retried(sample_dirs, tmp_path, monkeypatch, waits):
    refused = stream_error("The response was filtered due to the prompt triggering the content management policy.")
    model = FailingModel([submit(good_report())], failures=1, error=refused)
    with pytest.raises(APIError, match="content management policy"):
        await _run(sample_dirs, tmp_path, monkeypatch, model)
    assert waits == [] and model.asked == 1


# --- Azure busy (peak load): the same retry, with longer waits ------------------------


def test_a_busy_reply_is_told_by_its_words_and_is_not_a_rate_limit():
    assert is_busy(AZURE_BUSY) and not is_rate_limit(None, None, AZURE_BUSY)
    assert not is_busy(AZURE_MESSAGE) and not is_busy("Internal server error") and not is_busy(None)


def test_a_busy_wait_doubles_up_to_two_minutes():
    assert [wait_before(n, busy=True) for n in range(1, 7)] == [30.0, 60.0, 120.0, 120.0, 120.0, 120.0]


async def test_a_busy_reply_on_the_first_turn_makes_the_agent_wait_and_try_again(
        sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=2, error=stream_error(AZURE_BUSY))
    out = io.StringIO()
    outcome = await _run(sample_dirs, tmp_path, monkeypatch, model, Commentary(stream=out))
    assert outcome.report_json.is_file() and model.asked == 3
    assert waits == [30.0, 60.0]
    said = out.getvalue()
    assert "the model service is busy (high demand): waiting 30s, then trying again (try 1 of 6)" in said
    assert "the model service is busy (high demand): waiting 60s, then trying again (try 2 of 6)" in said


async def test_a_busy_spell_that_does_not_end_stops_the_run_after_six_tries(
        sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=99, error=stream_error(AZURE_BUSY))
    with pytest.raises(APIError, match="high demand"):
        await _run(sample_dirs, tmp_path, monkeypatch, model)
    assert waits == [30.0, 60.0, 120.0, 120.0, 120.0, 120.0]  # about ten minutes in all, then it stops
    assert model.asked == 7


# --- No answer at all (read timeout, dropped connection): the same waits as busy ------


def timed_out() -> APITimeoutError:
    """What the OpenAI client raised when Azure took a turn and then sent nothing for ten minutes."""
    return APITimeoutError(request=httpx.Request("POST", "https://example.test/openai/v1/responses"))


def dropped() -> APIConnectionError:
    return APIConnectionError(request=httpx.Request("POST", "https://example.test/openai/v1/responses"))


@pytest.mark.parametrize("error, why", [(timed_out(), "the model service did not answer in time"),
                                        (dropped(), "the connection to the model service dropped")])
async def test_a_turn_with_no_answer_is_sent_again(error, why, sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=1, error=error)
    out = io.StringIO()
    outcome = await _run(sample_dirs, tmp_path, monkeypatch, model, Commentary(stream=out))
    assert outcome.report_json.is_file() and model.asked == 2
    assert waits == [30.0]
    assert f"{why}: waiting 30s, then trying again (try 1 of 6)" in out.getvalue()


async def test_a_model_that_never_answers_stops_the_run_after_six_tries(
        sample_dirs, tmp_path, monkeypatch, waits):
    model = FailingModel([submit(good_report())], failures=99, error=timed_out())
    with pytest.raises(APITimeoutError):
        await _run(sample_dirs, tmp_path, monkeypatch, model)
    assert waits == [30.0, 60.0, 120.0, 120.0, 120.0, 120.0] and model.asked == 7
