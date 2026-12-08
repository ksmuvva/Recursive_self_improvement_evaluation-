"""Wait and try again when the model provider says its rate limit was reached.

A model deployment has a token rate (tokens per minute). Late in a run the agent
sends a large context on every turn, and a few quick turns in a row can go over
that rate. The provider then answers "exceeded token rate limit". The reply can
arrive inside the streamed response, with no HTTP status, where neither the OpenAI
client nor the Agents SDK tries again by default: the run ended there and its work
was lost.

The limit clears by itself within about a minute, so the agent waits and sends the
same turn again: 15 seconds, then 30, then 60 at a time, six times at most. A limit
that still has not cleared after that ends the run, as before. No other error is
retried here.
"""

from __future__ import annotations

from collections.abc import Callable

from agents.retry import ModelRetrySettings, RetryDecision, RetryPolicyContext

MAX_TRIES = 6
FIRST_WAIT = 15.0  # seconds; doubled after each try
LONGEST_WAIT = 60.0  # a token rate is counted per minute
LONGEST_ASKED_WAIT = 120.0  # the most we wait when the provider names a time itself

RATE_LIMIT_CODES = frozenset({"rate_limit_exceeded", "too_many_requests", "429"})


def is_rate_limit(status_code: int | None, error_code: str | None, message: str | None) -> bool:
    """Whether an error from the provider says the rate limit was reached.

    By HTTP status when there is one, by the error code when the provider gives one,
    and otherwise by its words: an error sent inside a stream carries only a message.
    """
    return (status_code == 429 or (error_code or "").lower() in RATE_LIMIT_CODES
            or "rate limit" in (message or "").lower())


def wait_before(attempt: int, retry_after: float | None = None) -> float:
    """Seconds to wait before try number ``attempt`` (from 1); the provider's own figure when it gives one."""
    if retry_after:
        return min(retry_after, LONGEST_ASKED_WAIT)
    return min(FIRST_WAIT * 2 ** (attempt - 1), LONGEST_WAIT)


def rate_limit_retry(notify: Callable[[str], None] | None = None) -> ModelRetrySettings:
    """Model settings that make a rate-limit reply cost a wait, not the run. ``notify`` is told of each wait."""

    def policy(context: RetryPolicyContext) -> bool | RetryDecision:
        error = context.normalized
        if not is_rate_limit(error.status_code, error.error_code, error.message):
            return False
        delay = wait_before(context.attempt, error.retry_after)
        if notify is not None:
            notify(f"the model's rate limit was reached: waiting {delay:.0f}s, then trying again "
                   f"(try {context.attempt} of {context.max_retries})")
        return RetryDecision(retry=True, delay=delay, reason="rate limit")

    return ModelRetrySettings(max_retries=MAX_TRIES, policy=policy)
