"""Wait and try again when the model provider says its rate limit was reached.

A model deployment has a token rate (tokens per minute). Late in a run the agent
sends a large context on every turn, and a few quick turns in a row can go over
that rate. The provider then answers "exceeded token rate limit". The reply can
arrive inside the streamed response, with no HTTP status, where neither the OpenAI
client nor the Agents SDK tries again by default: the run ended there and its work
was lost.

The limit clears by itself within about a minute, so the agent waits and sends the
same turn again: 15 seconds, then 30, then 60 at a time, six times at most. A limit
that still has not cleared after that ends the run, as before.

Azure has a second, similar reply: when its servers are busy it turns larger
requests away ("The system is currently experiencing high demand ... exceeds the
maximum usage size allowed during peak load"). That is not about your own token
rate, and it can come on the very first turn. It also clears by itself, but more
slowly, so the waits are longer: 30 seconds, then 60, then 120 at a time, six times
at most (about ten minutes in all).

Under the same load Azure sometimes takes a request and then never answers it: the
client gives up after its read timeout ("Request timed out"), or the connection
drops. No answer arrived, so sending the turn again does nothing twice; it gets the
same waits as a busy reply. No other error is retried here.
"""

from __future__ import annotations

from collections.abc import Callable

from agents.retry import ModelRetrySettings, RetryDecision, RetryPolicyContext

MAX_TRIES = 6
FIRST_WAIT = 15.0  # seconds; doubled after each try
LONGEST_WAIT = 60.0  # a token rate is counted per minute
LONGEST_ASKED_WAIT = 120.0  # the most we wait when the provider names a time itself

RATE_LIMIT_CODES = frozenset({"rate_limit_exceeded", "too_many_requests", "429"})

# Azure's words when its servers are busy (no status or code inside a stream, only the message).
BUSY_WORDS = ("high demand", "peak load")
BUSY_FIRST_WAIT = 30.0
BUSY_LONGEST_WAIT = 120.0


def is_rate_limit(status_code: int | None, error_code: str | None, message: str | None) -> bool:
    """Whether an error from the provider says the rate limit was reached.

    By HTTP status when there is one, by the error code when the provider gives one,
    and otherwise by its words: an error sent inside a stream carries only a message.
    """
    return (status_code == 429 or (error_code or "").lower() in RATE_LIMIT_CODES
            or "rate limit" in (message or "").lower())


def is_busy(message: str | None) -> bool:
    """Whether the provider says its servers are too busy for the request just now (Azure peak load)."""
    text = (message or "").lower()
    return any(words in text for words in BUSY_WORDS)


def wait_before(attempt: int, retry_after: float | None = None, busy: bool = False) -> float:
    """Seconds to wait before try number ``attempt`` (from 1); the provider's own figure when it gives one."""
    if retry_after:
        return min(retry_after, LONGEST_ASKED_WAIT)
    if busy:
        return min(BUSY_FIRST_WAIT * 2 ** (attempt - 1), BUSY_LONGEST_WAIT)
    return min(FIRST_WAIT * 2 ** (attempt - 1), LONGEST_WAIT)


def rate_limit_retry(notify: Callable[[str], None] | None = None) -> ModelRetrySettings:
    """Model settings that make a rate-limit or busy reply cost a wait, not the run. ``notify`` hears of each wait."""

    def policy(context: RetryPolicyContext) -> bool | RetryDecision:
        error = context.normalized
        if is_rate_limit(error.status_code, error.error_code, error.message):
            busy, why = False, "the model's rate limit was reached"
        elif is_busy(error.message):
            busy, why = True, "the model service is busy (high demand)"
        elif error.is_timeout:
            busy, why = True, "the model service did not answer in time"
        elif error.is_network_error and not error.is_abort:
            busy, why = True, "the connection to the model service dropped"
        else:
            return False
        delay = wait_before(context.attempt, error.retry_after, busy=busy)
        if notify is not None:
            notify(f"{why}: waiting {delay:.0f}s, then trying again "
                   f"(try {context.attempt} of {context.max_retries})")
        return RetryDecision(retry=True, delay=delay, reason=why)

    return ModelRetrySettings(max_retries=MAX_TRIES, policy=policy)
